"""The Pingwin bot: loads features, syncs slash commands, and runs housekeeping
(failover check-ins, settings auto-reload, update checks)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import random
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from . import keepawake, syncmerge, updater
from .config import (
    PROJECT_ROOT,
    Config,
    config_path,
    data_dir,
    load_config,
    load_node,
    load_secrets,
    secrets_path,
)
from .dashboard.server import Dashboard
from .failover import Coordinator
from .persona import Persona, load_persona, persona_path

log = logging.getLogger("pingwin")
CONFLICT_CHECK_SECONDS = 300  # how often the answering PC looks for SyncThing conflict copies to merge

EXTENSIONS = (
    "pingwin.cogs.core",
    "pingwin.cogs.roles",
    "pingwin.cogs.timezones",
    "pingwin.cogs.events",
    "pingwin.cogs.birthdays",
    "pingwin.cogs.movienight",
    "pingwin.cogs.voicerating",
    "pingwin.cogs.gameday",
    "pingwin.cogs.streams",
    "pingwin.cogs.welcome",
    "pingwin.cogs.modlog",
    "pingwin.cogs.attendance",
)

SYNC_STATE = PROJECT_ROOT / ".synced-commands.json"  # per PC; remembers what Discord already has
EXIT_RESTART = 3  # scripts/run_pingwin (.cmd or .sh) pulls updates and restarts right away
EXIT_STOP = 5  # scripts/run_pingwin (.cmd or .sh) stops instead of restarting

# Discord errors meaning "another Pingwin already answered" or "too late to answer".
ALREADY_HANDLED = {40060, 10062}


class PingwinTree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # Standby PCs stay silent; the active PC answers.
        return getattr(interaction.client, "is_active", True)


class Pingwin(commands.Bot):
    def __init__(self, config: Config, *, without_privileged: bool = False) -> None:
        intents = discord.Intents.default()
        # Privileged intents only when a feature needs them (they must also be on in the Developer Portal).
        # without_privileged: Discord refused them, so run without and pause the features that need them.
        intents.members = config.features.needs_members and not without_privileged
        intents.message_content = config.features.needs_message_content and not without_privileged
        self.missing_intents: list[str] = []
        if without_privileged:
            if config.features.needs_members:
                self.missing_intents.append("Server Members Intent")
            if config.features.needs_message_content:
                self.missing_intents.append("Message Content Intent")
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
            tree_cls=PingwinTree,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
        )
        self.config: Config = config
        self.persona: Persona = load_persona(config.persona)
        self.node = load_node()
        self.coordinator = Coordinator(self)
        self.gateway_connected = False
        self.started_at: datetime = discord.utils.utcnow()
        self.exit_code = 0
        self.update_status: dict | None = None  # last update check, shown on the dashboard
        self.restart_needed = False
        self.dashboard = Dashboard(self)
        self._watched: dict[Path, float] = {}
        self._housekeeping_task: asyncio.Task | None = None
        self._remember_settings_files()

    # ----- state ---------------------------------------------------------
    @property
    def is_active(self) -> bool:
        return self.coordinator.active

    @property
    def files_old(self) -> bool:
        """This laptop took over with shared files that may be out of date (see failover.py): don't pay anyone."""
        return bool(getattr(self.coordinator, "files_old", False))

    # ----- startup -------------------------------------------------------
    async def setup_hook(self) -> None:
        self.tree.on_error = self.on_app_command_error
        for ext in EXTENSIONS:
            await self.load_extension(ext)
        self._nest_commands()

        await self._sync_commands()
        failover = self.config.failover
        log.info("This PC is %r; settings from %s", self.node.name, config_path())
        if failover.warning:
            log.warning("%s", failover.warning)
        if failover.active and failover.rank(self.node.name) > len(failover.pcs):
            log.warning(
                "%r isn't in [failover] pcs %s, so it only steps in when every listed PC is offline",
                self.node.name,
                list(failover.pcs),
            )

        await self.dashboard.start()

    def _nest_commands(self) -> None:
        """Put every command group under /pingwin (/pingwin movie ..., /pingwin birthday ...).

        Lots of bots share a server, so one /pingwin entry keeps Pingwin's commands together.
        """
        root = self.tree.get_command("pingwin")
        if not isinstance(root, app_commands.Group):
            return
        for cmd in list(self.tree.get_commands()):
            if cmd is root or not isinstance(cmd, app_commands.Group):
                continue
            self.tree.remove_command(cmd.name)
            root.add_command(cmd)

    async def command_mention(self, path: str) -> str:
        """A clickable /pingwin command for a message, like </pingwin movie pollinfo:123>, or plain text when
        Discord won't say the command's ID."""
        if getattr(self, "_root_command_id", None) is None:
            guild = discord.Object(id=self.config.guild_id) if self.config.guild_id else None
            try:
                cmds = await self.tree.fetch_commands(guild=guild)
            except discord.HTTPException:
                return f"`/pingwin {path}`"
            self._root_command_id = next((c.id for c in cmds if c.name == "pingwin"), 0)
        return f"</pingwin {path}:{self._root_command_id}>" if self._root_command_id else f"`/pingwin {path}`"

    async def _sync_commands(self) -> None:
        """Register slash commands with Discord, but only when they've changed.

        Re-registering on every start can hit Discord's rate limits after a few quick
        restarts, which makes startup look stuck for a while.
        """
        guild = discord.Object(id=self.config.guild_id) if self.config.guild_id else None
        if guild:
            self.tree.copy_global_to(guild=guild)
        try:
            payload = [c.to_dict(self.tree) for c in self.tree.get_commands(guild=guild)]
            fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
        except Exception:  # never let the shortcut block a real sync
            fingerprint = None
        app_id = self.application_id or 0
        key = f"{app_id}:{guild.id if guild else 'global'}"
        try:
            saved = json.loads(SYNC_STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        if fingerprint and saved.get(key) == fingerprint:
            log.info("Slash commands are up to date")
            return

        log.info("Registering slash commands with Discord (this can take a moment)...")
        synced = await self.tree.sync(guild=guild)
        self._root_command_id = next((c.id for c in synced if c.name == "pingwin"), None)
        where = f"server {guild.id}" if guild else "all servers (can take up to an hour to appear)"
        log.info("Registered %d slash command(s) for %s", len(synced), where)
        if fingerprint:
            saved[key] = fingerprint
            try:
                SYNC_STATE.write_text(json.dumps(saved, indent=2), encoding="utf-8")
            except OSError:
                pass

    async def close(self) -> None:
        keepawake.update(False)
        await self.dashboard.stop()
        await super().close()

    async def on_ready(self) -> None:
        self.gateway_connected = True
        log.info("Logged in as %s in %d server(s)", self.user, len(self.guilds))
        if self._housekeeping_task is None or self._housekeeping_task.done():
            self._housekeeping_task = asyncio.create_task(self._housekeeping(), name="pingwin-housekeeping")
        if self.is_active:
            await self.apply_nickname()

    async def on_resumed(self) -> None:
        self.gateway_connected = True

    async def on_disconnect(self) -> None:
        self.gateway_connected = False

    async def on_guild_join(self, guild: discord.Guild) -> None:
        if self.is_active:
            await self.apply_nickname(guild)

    async def on_pingwin_active(self) -> None:
        await self.apply_nickname()

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        """An edit to the failover status message: if another PC just took the job, step aside right away."""
        cfg = self.config.failover
        if cfg.active and payload.channel_id == cfg.status_channel_id:
            self.coordinator.lease_edited(str((payload.data or {}).get("content") or ""))

    # ----- housekeeping loop ---------------------------------------------
    async def _housekeeping(self) -> None:
        next_update_check = time.monotonic() + 120
        next_conflict_check = time.monotonic() + 60
        while not self.is_closed():
            self._auto_reload()
            try:
                await self.coordinator.tick()
            except Exception:
                log.exception("Failover check-in failed")
                await self.coordinator.after_error()
            if self.node.laptop:
                keepawake.update(self.is_active)

            if self.is_active and time.monotonic() >= next_conflict_check:
                next_conflict_check = time.monotonic() + CONFLICT_CHECK_SECONDS
                await self.sort_out_conflicts()

            minutes = self.config.update_check_minutes
            if minutes and time.monotonic() >= next_update_check:
                next_update_check = time.monotonic() + minutes * 60
                if await updater.update_available(PROJECT_ROOT):
                    log.info("Restarting to install the update")
                    await self.restart()
                    return
                if updater.problem:  # an update that won't be installed (like an unsigned one): show why
                    self.update_status = {
                        "available": False,
                        "problem": updater.problem,
                        "checked_at": discord.utils.utcnow().isoformat(),
                    }

            await self.coordinator.sleep(self.config.failover.heartbeat_seconds + random.uniform(0, 3))

    async def sort_out_conflicts(self) -> list[str]:
        """Merge the SyncThing conflict copies of state files that Pingwin can be sure about (see syncmerge).

        Only the PC that's answering does this. It runs with nothing to wait on between reading and saving, and
        holds attendance's lock, so a payout can't be saved in between."""
        cog = self.get_cog("Attendance")
        lock = cog._one_at_a_time() if cog is not None else contextlib.nullcontext()
        try:
            async with lock:
                return syncmerge.sort_out(data_dir())
        except Exception:
            log.exception("Sorting out sync conflicts failed")
            return []

    async def restart(self) -> None:
        self.exit_code = EXIT_RESTART
        await self.close()

    async def stop(self) -> None:
        """Shut down for good (until someone starts Pingwin again)."""
        self.exit_code = EXIT_STOP
        await self.close()

    # ----- settings ------------------------------------------------------
    def _settings_files(self) -> list[Path]:
        files = [config_path(), secrets_path()]
        try:
            files.append(persona_path(self.config.persona))
        except Exception:
            pass
        return files

    def _fingerprints(self) -> dict[Path, Any]:
        """Each settings file's time and contents: a file rewritten within the clock's resolution (two saves
        in a row, a quick sync) still counts as changed."""
        out: dict[Path, Any] = {}
        for p in self._settings_files():
            try:
                out[p] = (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            except OSError:
                continue
        return out

    def _remember_settings_files(self) -> None:
        self._watched = self._fingerprints()

    def _auto_reload(self) -> None:
        """Pick up edits to config.toml / the persona / secrets.env (e.g. synced by SyncThing) without a restart."""
        current = self._fingerprints()
        if current == self._watched:
            return
        try:
            self.reload_settings()
            log.info("Settings changed on disk; reloaded")
        except Exception as e:
            log.error("Settings changed but couldn't be loaded, keeping the old ones: %s", e)
            self._watched = current  # don't retry until the file changes again

    def _reload_secrets(self) -> None:
        try:
            changed = load_secrets()
        except Exception as e:  # never let a bad secrets.env stop config.toml from loading
            log.error("Couldn't read secrets.env, keeping the keys already loaded: %s", e)
            return
        if changed:
            log.info("Keys updated from secrets.env: %s", ", ".join(sorted(changed)))  # names only, never values
        if "DISCORD_TOKEN" in changed and os.environ.get("DISCORD_TOKEN", "").strip() != self.config.token:
            log.warning("The Discord token in secrets.env changed; restart Pingwin to use the new one")
            self.restart_needed = True

    def reload_settings(self) -> None:
        """Reload config.toml, the persona and secrets.env. Raises ConfigError on bad files."""
        self._reload_secrets()
        config = load_config(require_token=False)
        persona = load_persona(config.persona)
        old = self.config.features
        if (old.needs_members, old.needs_message_content) != (
            config.features.needs_members,
            config.features.needs_message_content,
        ):
            log.warning("A feature change needs different Discord intents; restart Pingwin to apply it")
            self.restart_needed = True
        if config.failover.warning and config.failover != self.config.failover:
            log.warning("%s", config.failover.warning)
        self.config = replace(config, token=self.config.token)
        self.persona = persona
        self._remember_settings_files()
        if self.is_active:
            asyncio.get_running_loop().create_task(self.apply_nickname())

    # ----- helpers -------------------------------------------------------
    @property
    def home_guild(self) -> discord.Guild | None:
        """The server Pingwin looks after (guild_id, or the only server it's in)."""
        if self.config.guild_id and (g := self.get_guild(self.config.guild_id)):
            return g
        return self.guilds[0] if self.guilds else None

    @property
    def features(self):
        return self.config.features

    def role_named(self, guild: discord.Guild | None, name: str | None) -> discord.Role | None:
        if not guild or not name:
            return None
        key = name.casefold()
        return next((r for r in guild.roles if r.name.casefold() == key), None)

    def text_channel(self, channel_id: int | None) -> discord.TextChannel | None:
        ch = self.get_channel(channel_id) if channel_id else None
        return ch if isinstance(ch, discord.TextChannel) else None

    def is_mod(self, member: discord.abc.User, mod_role: str | None = None) -> bool:
        if not isinstance(member, discord.Member):
            return False
        from .dashboard.auth import has_named_role

        if has_named_role(member, mod_role):
            return True
        perms = member.guild_permissions
        return perms.manage_roles or perms.manage_guild or perms.administrator

    async def apply_nickname(self, guild: discord.Guild | None = None) -> None:
        nick = self.persona.nickname
        if not nick:
            return
        for g in [guild] if guild else self.guilds:
            if g.me.nick == nick:
                continue
            try:
                await g.me.edit(nick=nick)
                log.info("Set nickname to %r in %s", nick, g.name)
            except discord.Forbidden:
                log.warning("No permission to change my nickname in %s (needs Change Nickname)", g.name)
            except discord.HTTPException as e:
                log.warning("Couldn't set nickname in %s: %s", g.name, e)

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        original = getattr(error, "original", error)
        if isinstance(original, discord.HTTPException) and original.code in ALREADY_HANDLED:
            return
        if isinstance(error, app_commands.MissingPermissions):
            msg = (
                "You need the "
                + ", ".join(p.replace("_", " ").title() for p in error.missing_permissions)
                + " permission for that."
            )
        elif isinstance(error, app_commands.CheckFailure):
            msg = "You can't use that command here."
        else:
            log.exception("Slash command failed", exc_info=error)
            msg = "Something went wrong on my end. A mod can check logs/pingwin.log."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass
