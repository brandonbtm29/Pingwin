"""Event attendance and Frumples.

While a Discord Event runs, Pingwin notes who's in its voice channel (and who taps "I'm here" for
in-person events). When it ends, everyone who stayed long enough counts as attending. Pingwin then
adds the reward to their UnbelievaBoat balance and posts a recap.

A session starts when the event goes live (or its start time passes) and ends when the event ends,
its end time passes, or its voice channel has been empty for a while. Everything lives in the shared
settings folder (state/attendance.json), so a backup PC can pick up a running event.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import store
from . import events

if TYPE_CHECKING:
    from ..bot import Pingwin

log = logging.getLogger("pingwin.attendance")
STATE = "attendance"
UNB_API = "https://unbelievaboat.com/api/v1"
EMPTY_ENDS_AFTER = 15 * 60  # a voice event with nobody left for this long is over
LONGEST = 8 * 3600  # no event runs longer than this
KEEP_DAYS = 120
CODE_LETTERS = "ACDEFHJKMNPRTVWXY"  # no look-alikes

# A laptop that took over with out-of-date lists can't tell what's been paid already.
OLD_FILES = (
    "Nothing changed: I'm running on a laptop whose lists may be out of date, so I can't tell what's been paid. "
    "Try again once another PC is back."
)


# --------------------------------------------------------------------- pure helpers (tested)
def threshold(min_minutes: int, duration_s: float) -> float:
    """Seconds someone must be there. Short events only need half their length (but at least 5 minutes)."""
    return min(min_minutes * 60, max(300.0, duration_s * 0.5))


def seconds_present(session: dict[str, Any], uid: str, now: float) -> float:
    total = float(session["seconds"].get(uid, 0))
    if uid in session["open"]:
        total += max(0.0, now - session["open"][uid])
    return total


def attendees(session: dict[str, Any], min_minutes: int, now: float) -> list[str]:
    end = session.get("ended_at") or now
    need = threshold(min_minutes, end - session["started_at"])
    people = {u for u in set(session["seconds"]) | set(session["open"]) if seconds_present(session, u, end) >= need}
    people |= set(session["checked_in"]) | set(session["added"])
    people -= set(session["removed"])
    return sorted(people)


def someone_counted(session: dict[str, Any], min_minutes: int, now: float) -> bool:
    """Whether anyone has been in the voice channel long enough to count so far. Until then an empty channel
    doesn't end the event: someone popping in early and leaving shouldn't close it before the others arrive."""
    need = threshold(min_minutes, now - session["started_at"])
    return any(seconds_present(session, u, now) >= need for u in set(session["seconds"]) | set(session["open"]))


def reward_for(name: str, description: str, cfg) -> int | None:
    """The Frumples for an event, or None when Pingwin doesn't take attendance at it. The first row of "Frumples by
    event" whose keywords are in the event's name wins (whole words, any case, like the event reminders' roles); the
    description only counts when no row matches the name. A row with 0 skips its events. Events that match no row get
    the usual amount, unless they're set to be skipped."""
    row = matching_row(name, description, cfg)
    if row is not None:
        amount = int(getattr(row, "amount", 0) or 0)
        return amount if amount > 0 else None
    if getattr(cfg, "unlisted", "usual") == "skip":
        return None
    return int(cfg.amount)


def matching_row(name: str, description: str, cfg):
    """The "Frumples by event" row for an event (see reward_for), or None."""
    rows = getattr(cfg, "rewards", ()) or ()
    for where in (name or "", description or ""):
        for row in rows:
            if any(events.keyword_in(kw, where) for kw in getattr(row, "keywords", ()) or ()):
                return row
    return None


def voice_for(name: str, description: str, cfg) -> list[int]:
    """The voice channels the event's row ticks under *Also count people in* (counted with the event's own)."""
    row = matching_row(name, description, cfg)
    v = getattr(row, "voice", None) if row is not None else None
    if isinstance(v, int):  # one channel, as saved before 0.50
        return [v] if v else []
    return [int(c) for c in v or () if c]


def awards_for(people: list[str], creator: str | None, amount: int, host_bonus: int) -> dict[str, int]:
    return {u: amount + (host_bonus if creator and u == creator else 0) for u in people}


def new_code() -> str:
    return "".join(secrets.choice(CODE_LETTERS) for _ in range(4))


def session_key(event_id: int, start: datetime) -> str:
    """Recurring events reuse their ID, so the date is part of the key."""
    return f"{event_id}-{start.astimezone(UTC):%Y%m%d%H%M}"


def rooms(session: dict[str, Any]) -> set[int]:
    """The voice channels an event's attendance counts: its own, plus any chosen under *Count people in*."""
    out = {session.get("channel_id"), *session.get("also", [])}
    out.discard(None)
    return out


def voice_join(session: dict[str, Any], uid: str, now: float) -> None:
    session["open"].setdefault(uid, now)


def voice_leave(session: dict[str, Any], uid: str, now: float) -> None:
    start = session["open"].pop(uid, None)
    if start is not None:
        session["seconds"][uid] = session["seconds"].get(uid, 0) + max(0.0, now - start)
        session["last_voice"] = now  # someone was there until now


# --------------------------------------------------------------------- UnbelievaBoat
class PayoutError(Exception):
    pass


async def add_to_unbelievaboat(
    http: aiohttp.ClientSession, token: str, guild_id: int, user_id: str, amount: int, balance: str, reason: str
) -> None:
    async with http.patch(
        f"{UNB_API}/guilds/{guild_id}/users/{user_id}",
        json={balance: amount, "reason": reason[:200]},
        headers={"Authorization": token},
    ) as r:
        if r.status == 200:
            return
        if r.status == 401:
            raise PayoutError("UnbelievaBoat didn't accept the API token")
        if r.status == 403:
            raise PayoutError("the UnbelievaBoat application isn't authorized for this server (Economy permission)")
        if r.status == 429:
            raise PayoutError("UnbelievaBoat asked Pingwin to slow down; try again in a minute")
        text = (await r.text())[:150]
        raise PayoutError(f"UnbelievaBoat said {r.status}: {text}")


# --------------------------------------------------------------------- check-in button
class CheckInButton(discord.ui.DynamicItem[discord.ui.Button], template=r"pingwin:att:(?P<key>[0-9]+-[0-9]+)"):
    def __init__(self, key: str) -> None:
        super().__init__(
            discord.ui.Button(
                label="I'm here", emoji="📍", style=discord.ButtonStyle.success, custom_id=f"pingwin:att:{key}"
            )
        )
        self.key = key

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(match["key"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return getattr(interaction.client, "is_active", True)

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: Pingwin = interaction.client  # type: ignore[assignment]
        session = store.load(STATE).get("sessions", {}).get(self.key)
        if session is None or session.get("finalized"):
            await interaction.response.send_message("Check-in for this event has closed.", ephemeral=True)
            return
        if session.get("code"):
            await interaction.response.send_modal(CodeModal(self.key))
            return
        await interaction.response.send_message(check_in(bot, self.key, str(interaction.user.id)), ephemeral=True)


class PayoutButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"pingwin:attpay:(?P<key>[0-9]+-[0-9]+):(?P<op>pay|skip)"
):
    """Pay or Skip on an event's payout card (when a mod approves each event's payout)."""

    def __init__(self, key: str, op: str) -> None:
        pay = op == "pay"
        super().__init__(
            discord.ui.Button(
                label="Pay them" if pay else "Skip (paid by hand)",
                emoji="✅" if pay else "🚫",
                style=discord.ButtonStyle.success if pay else discord.ButtonStyle.secondary,
                custom_id=f"pingwin:attpay:{key}:{op}",
            )
        )
        self.key, self.op = key, op

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(match["key"], match["op"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return getattr(interaction.client, "is_active", True)

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: Pingwin = interaction.client  # type: ignore[assignment]
        cog = bot.get_cog("Attendance")
        session = store.load(STATE).get("sessions", {}).get(self.key)
        host = str((session or {}).get("creator_id") or "")
        if not (bot.is_mod(interaction.user) or str(interaction.user.id) == host):
            await interaction.response.send_message("That's for mods and the event's host.", ephemeral=True)
            return
        if cog is None:
            await interaction.response.send_message("Attendance isn't running right now.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        name = getattr(interaction.user, "display_name", interaction.user.name)
        msg = await cog.decide(self.key, self.op, name)
        await interaction.followup.send(msg, ephemeral=True)


def payout_view(key: str) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(PayoutButton(key, "pay"))
    view.add_item(PayoutButton(key, "skip"))
    return view


class CodeModal(discord.ui.Modal, title="Check in"):
    code = discord.ui.TextInput(label="Code the host announced", min_length=4, max_length=4)

    def __init__(self, key: str) -> None:
        super().__init__()
        self.key = key

    async def on_submit(self, interaction: discord.Interaction) -> None:
        session = store.load(STATE).get("sessions", {}).get(self.key)
        if session is None or session.get("finalized"):
            await interaction.response.send_message("Check-in for this event has closed.", ephemeral=True)
            return
        if str(self.code.value).strip().upper() != session.get("code"):
            await interaction.response.send_message("That's not the code. Ask the host for it.", ephemeral=True)
            return
        await interaction.response.send_message(
            check_in(interaction.client, self.key, str(interaction.user.id)),
            ephemeral=True,  # type: ignore[arg-type]
        )


def check_in(bot: Pingwin, key: str, uid: str) -> str:
    state = store.load(STATE)
    session = state.get("sessions", {}).get(key)
    if session is None or session.get("finalized"):
        return "Check-in for this event has closed."
    if uid in session["checked_in"]:
        return "You're already checked in. 👍"
    session["checked_in"].append(uid)
    store.save(STATE, state)
    return f"Checked in to **{session['name']}**. Have fun! 🐧"


# --------------------------------------------------------------------- the cog
class Attendance(commands.GroupCog, group_name="attendance", group_description="Event attendance"):
    def __init__(self, bot: Pingwin) -> None:
        self.bot = bot
        self.http: aiohttp.ClientSession | None = None
        self.check.start()

    def cog_unload(self) -> None:
        self.check.cancel()
        if self.http and not self.http.closed:
            self.bot.loop.create_task(self.http.close())

    @property
    def cfg(self):
        return self.bot.features.attendance

    def _on(self) -> bool:
        return bool(self.cfg.enabled and self.bot.is_active)

    # ----- voice tracking --------------------------------------------------
    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        if member.bot or not self._on():
            return
        b = before.channel.id if before.channel else None
        a = after.channel.id if after.channel else None
        if a == b:
            return
        state = store.load(STATE)
        now = time.time()
        changed = False
        for s in state.get("sessions", {}).values():
            counted = rooms(s)
            if s.get("finalized") or not counted:
                continue
            was, now_in = b in counted, a in counted
            if was and not now_in:
                voice_leave(s, str(member.id), now)
                changed = True
            if now_in:  # joined, or moved between two counted channels (their time keeps going)
                if not was:
                    voice_join(s, str(member.id), now)
                s["last_voice"] = now
                changed = True
        if changed:
            store.save(STATE, state)

    def _http(self) -> aiohttp.ClientSession:
        if self.http is None or self.http.closed:
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
        return self.http

    def _in_channel(self, guild: discord.Guild, channel_id: int | None) -> set[str]:
        ch = guild.get_channel(channel_id) if channel_id else None
        if ch is None or not hasattr(ch, "voice_states"):  # voice and stage channels
            return set()
        out = set()
        for uid in ch.voice_states:
            m = guild.get_member(uid)
            if m is None or not m.bot:
                out.add(str(uid))
        return out

    # ----- the clock -------------------------------------------------------
    def _one_at_a_time(self) -> asyncio.Lock:
        """Attendance changes wait for each other: each loads the file, may wait on UnbelievaBoat, then saves.
        Two at once (a double click, or two mods) could pay someone twice or take back twice."""
        return self.__dict__.setdefault("_lock", asyncio.Lock())

    @tasks.loop(minutes=1)
    async def check(self) -> None:
        async with self._one_at_a_time():
            await self._check()

    async def _check(self) -> None:
        if not self._on():
            return
        guild = self.bot.home_guild
        if guild is None:
            return
        state = store.load(STATE)
        sessions: dict[str, Any] = state.setdefault("sessions", {})
        now = time.time()
        nowdt = discord.utils.utcnow()
        changed = False
        live_keys = set()
        rules = await self._repeat_rules(guild)

        for event in guild.scheduled_events:
            start = event.start_time
            if event.status == discord.EventStatus.scheduled:
                # A repeating event nobody started stays on its old date in Discord: use its next date instead.
                start = events.effective_start(event, rules.get(event.id), nowdt, self.bot.features.tz)
            if event.status == discord.EventStatus.active or (
                event.status == discord.EventStatus.scheduled and start <= nowdt <= start + timedelta(hours=2)
            ):
                key = session_key(event.id, start)
                live_keys.add(key)
                ends = event.end_time + (start - event.start_time) if event.end_time else None
                if key not in sessions:
                    amount = reward_for(event.name, getattr(event, "description", "") or "", self.cfg)
                    if amount is None:
                        skipped = self.__dict__.setdefault("_skipped", set())
                        if key not in skipped:
                            skipped.add(key)
                            log.info("Not taking attendance for %s (0 Frumples, or it matches no row)", event.name)
                        continue
                    extra = voice_for(event.name, getattr(event, "description", "") or "", self.cfg)
                    sessions[key] = self._new_session(event, now, ends, extra)
                    sessions[key]["amount"] = amount
                    changed = True
                    log.info("Taking attendance for %s (%s each)", event.name, amount)
                    await self._post_checkin(event, key, sessions[key])
                s = sessions[key]
                if not s.get("finalized"):
                    s["name"] = event.name
                    if ends:
                        s["ends_at"] = ends.timestamp()

        by_event = {e.id: e for e in guild.scheduled_events}
        for key, s in sessions.items():
            if s.get("finalized"):
                continue
            # Catch up on anything missed (e.g. while another PC was answering).
            here = set().union(*(self._in_channel(guild, c) for c in rooms(s)))
            for uid in list(s["open"]):
                if uid not in here:
                    voice_leave(s, uid, now)
                    changed = True
            for uid in here - set(s["open"]):
                voice_join(s, uid, now)
                changed = True
            if here:
                s["last_voice"] = now
            event = by_event.get(s["event_id"])
            over = (
                event is None
                or event.status in (discord.EventStatus.completed, discord.EventStatus.canceled)
                or (key not in live_keys and event.status != discord.EventStatus.active)
                or (s.get("ends_at") and now >= s["ends_at"] and event.status != discord.EventStatus.active)
                or now - s["started_at"] > LONGEST
                # Everyone who came has left (people who are late, or pop in early, don't end it).
                or (
                    s.get("channel_id")
                    and someone_counted(s, self.cfg.min_minutes, now)
                    and not here
                    and now - s.get("last_voice", s["started_at"]) > EMPTY_ENDS_AFTER
                )
            )
            if over and not getattr(self.bot, "files_old", False):  # else a PC with current files ends it
                await self.finalize(guild, key, s, now)
                changed = True

        cutoff = now - KEEP_DAYS * 86400
        for key in [k for k, s in sessions.items() if s.get("finalized") and s["started_at"] < cutoff]:
            sessions.pop(key)
            changed = True
        if changed:
            store.save(STATE, state)

    @check.before_loop
    async def _wait(self) -> None:
        await self.bot.wait_until_ready()

    async def _repeat_rules(self, guild: discord.Guild) -> dict[int, dict]:
        """The events' repeat rules, from the event reminders (which read them every 10 minutes)."""
        reminders = self.bot.get_cog("EventReminders")
        if reminders is None or not hasattr(reminders, "_rules"):
            return {}
        try:
            return await reminders._rules(guild) or {}
        except Exception:  # the dates from Discord still work
            log.exception("Attendance: couldn't read the events' repeat rules")
            return {}

    def _new_session(
        self, event: discord.ScheduledEvent, now: float, ends: datetime | None, extra: list[int] | None = None
    ) -> dict[str, Any]:
        """A new attendance record. `extra` are voice channels to count people in as well as the event's own:
        people gather in one or another (2026-12-07 Beanbag Chairs; 2026-12-14 the event's own, once started)."""
        kind = {discord.EntityType.voice: "voice", discord.EntityType.stage_instance: "stage"}.get(
            event.entity_type, "external"
        )
        own = event.channel_id if kind != "external" else None
        extra = [c for c in dict.fromkeys(extra or []) if c != own]
        if extra:
            kind = "voice"
        s: dict[str, Any] = {
            "event_id": event.id,
            "name": event.name,
            "kind": kind,
            "channel_id": own or (extra[0] if extra else None),
            "also": extra if own else extra[1:],
            "creator_id": str(event.creator_id) if event.creator_id else None,
            "started_at": now,
            "ends_at": ends.timestamp() if ends else None,
            "last_voice": now,
            "seconds": {},
            "open": {},
            "checked_in": [],
            "added": [],
            "removed": [],
            "code": new_code() if self.cfg.require_code else None,
            "finalized": False,
            "awards": {},
        }
        return s

    async def _post_checkin(self, event: discord.ScheduledEvent, key: str, s: dict[str, Any]) -> None:
        mode = self.cfg.checkin
        if mode == "off" or (mode == "external" and s["kind"] != "external"):
            return
        channel = self.bot.text_channel(self.cfg.channel)
        if channel is None:
            log.warning("Attendance: no channel set for check-in buttons, or Pingwin can't post there")
            return
        view = discord.ui.View(timeout=None)
        view.add_item(CheckInButton(key))
        extra = " You'll need the code the host announces." if s.get("code") else ""
        try:
            msg = await channel.send(
                self.bot.persona.say("checkin_open", event=event.name) + extra,
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            s["checkin_message"] = [channel.id, msg.id]
        except discord.HTTPException as e:
            log.warning("Attendance: couldn't post the check-in button: %s", e)

    # ----- the end of an event ---------------------------------------------
    async def finalize(self, guild: discord.Guild, key: str, s: dict[str, Any], now: float) -> None:
        for uid in list(s["open"]):
            voice_leave(s, uid, now)
        s["ended_at"] = now
        s["finalized"] = True
        people = attendees(s, self.cfg.min_minutes, now)
        s["attendees"] = people
        log.info("%s ended: %d attended", s["name"], len(people))
        if s.get("checkin_message"):
            try:
                ch = guild.get_channel(s["checkin_message"][0])
                if isinstance(ch, discord.TextChannel):
                    await ch.get_partial_message(s["checkin_message"][1]).edit(
                        content=f"📍 Check-in for **{s['name']}** has closed.", view=None
                    )
            except discord.HTTPException:
                pass
        if not people:
            return
        amounts = awards_for(people, s.get("creator_id"), s.get("amount", self.cfg.amount), self.cfg.host_bonus)
        if getattr(self.cfg, "approve", False) and self.cfg.payout != "off":
            for uid, amount in amounts.items():  # nothing paid yet: a mod decides on the card
                s["awards"][uid] = {"amount": amount, "status": "waiting"}
            s["approval"] = {"state": "waiting"}
            await self.post_card(key, s, ping_host=True)
            return
        await self.pay(guild, s, amounts)
        await self.post_recap(s)

    async def pay(self, guild: discord.Guild, s: dict[str, Any], amounts: dict[str, int]) -> None:
        cfg = self.cfg
        token = self.bot.features.secret("UNBELIEVABOAT_TOKEN")
        paid_now: dict[str, int] = {}
        for uid, amount in amounts.items():
            rec = s["awards"].setdefault(uid, {"amount": amount, "status": "pending"})
            rec["amount"] = amount
            if rec.get("status") == "paid":
                continue
            if cfg.payout == "off" or amount == 0:
                rec["status"] = "skipped"
                continue
            if not token:
                rec.update(status="failed", error="no UnbelievaBoat token set")
                continue
            try:
                await add_to_unbelievaboat(
                    self._http(), token, guild.id, uid, amount, cfg.balance, f"Pingwin: attended {s['name']}"
                )
                rec.update(status="paid", error=None, at=time.time())
                paid_now[uid] = amount
            except (PayoutError, aiohttp.ClientError, TimeoutError) as e:
                rec.update(status="failed", error=str(e) or type(e).__name__)
                log.warning("Couldn't add %s to %s: %s", cfg.currency, uid, rec["error"])
        if paid_now:
            await self.post_payouts(s, paid_now)

    async def post_payouts(self, s: dict[str, Any], amounts: dict[str, int], taken_back: bool = False) -> None:
        """Say in the payout channel (if one is set) whose balance Pingwin just changed. Mentions don't ping."""
        channel = self.bot.text_channel(getattr(self.cfg, "payout_channel", None))
        if channel is None or not amounts:
            return
        cur = self.cfg.currency or "Frumples"
        where = "cash" if self.cfg.balance == "cash" else "bank"
        if taken_back:
            text = " · ".join(f"<@{uid}> -{a}" for uid, a in amounts.items())
            title = f"↩️ Took back {cur}: removed from {s['name']}"
        else:
            text = " · ".join(f"<@{uid}> +{a}" for uid, a in amounts.items())
            title = f"💰 Added {cur} for attending {s['name']}"
        embed = discord.Embed(title=title[:256], description=text[:3900], color=discord.Color.gold())
        embed.set_footer(
            text=f"{cur} {'taken from' if taken_back else 'added to'} each {where} balance in UnbelievaBoat."
        )
        try:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("Attendance: couldn't post the payouts: %s", e)

    def _card(self, key: str, s: dict[str, Any]) -> tuple[discord.Embed, discord.ui.View | None]:
        """The payout card: who Pingwin counted, and what happens next."""
        cur = self.cfg.currency or "Frumples"
        a = s.get("approval", {})
        lines = []
        for uid in s.get("attendees", []):
            amount = s["awards"].get(uid, {}).get("amount", s.get("amount", self.cfg.amount))
            lines.append(f"<@{uid}> +{amount}")
        n = len(s.get("attendees", []))
        if a.get("state") == "paid":
            title, color, view = f"💰 {s['name']}: {n} came, paid", discord.Color.green(), None
            foot = f"{cur} added by Pingwin. Approved by {a.get('by', 'a mod')}."
            failed = [u for u, w in s["awards"].items() if w.get("status") == "failed"]
            if failed:
                foot += f" Couldn't add {cur} for {len(failed)}: a mod can retry on the dashboard."
        elif a.get("state") == "skipped":
            title, color, view = f"🚫 {s['name']}: {n} came, not paid by Pingwin", discord.Color.dark_grey(), None
            foot = f"Skipped by {a.get('by', 'a mod')}: Pingwin adds no {cur} for this event."
        else:
            title, color, view = f"📋 {s['name']}: {n} came", discord.Color.orange(), payout_view(key)
            foot = (
                f"Pingwin pays these {cur} once a mod presses Pay. Skip if you've already paid by hand. "
                "Add or remove people first with /pingwin attendance or on the dashboard: this card updates."
            )
        embed = discord.Embed(title=title[:256], description=(" · ".join(lines) or "Nobody")[:3900], color=color)
        embed.set_footer(text=foot[:2048])
        return embed, view

    async def post_card(self, key: str, s: dict[str, Any], ping_host: bool = False) -> None:
        """Post the payout card, or update it if it's already posted."""
        embed, view = self._card(key, s)
        where = s.get("approval", {}).get("card")
        try:
            if where:
                channel = self.bot.text_channel(where[0])
                if channel is not None:
                    await channel.get_partial_message(where[1]).edit(embed=embed, view=view)
                    return
            channel = self.bot.text_channel(getattr(self.cfg, "recap_channel", None) or self.cfg.channel)
            if channel is None:
                return
            host = s.get("creator_id")
            text = None
            if ping_host and host:
                cur = self.cfg.currency or "Frumples"
                text = (
                    f"<@{host}> Pingwin is about to pay {cur} for **{s['name']}**: Pay, or Skip if you've paid by hand."
                )
            msg = await channel.send(
                text,
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions(users=[discord.Object(int(host))] if host else []),
            )
            s["approval"]["card"] = [channel.id, msg.id]
        except discord.HTTPException as e:
            log.warning("Attendance: couldn't post the payout card: %s", e)

    async def decide(self, key: str, op: str, by: str) -> str:
        """A mod pressed Pay or Skip on the payout card."""
        async with self._one_at_a_time():
            return await self._decide(key, op, by)

    async def _decide(self, key: str, op: str, by: str) -> str:
        state = store.load(STATE)
        s = state.get("sessions", {}).get(key)
        guild = self.bot.home_guild
        if s is None or guild is None:
            return "I can't find that event anymore."
        a = s.setdefault("approval", {})
        if a.get("state") in ("paid", "skipped"):
            return f"Already {a['state']} by {a.get('by', 'a mod')}."
        if getattr(self.bot, "files_old", False):
            return OLD_FILES
        cur = self.cfg.currency or "Frumples"
        a.update(by=by, at=time.time())
        if op == "pay":
            amounts = {u: w["amount"] for u, w in s["awards"].items() if w.get("status") in ("waiting", "failed")}
            a["state"] = "paid"
            await self.pay(guild, s, amounts)
            bad = [u for u in amounts if s["awards"][u]["status"] == "failed"]
            msg = (
                f"Couldn't add {cur} for {len(bad)}: {s['awards'][bad[0]]['error']}" if bad else f"Paid {len(amounts)}."
            )
        else:
            a["state"] = "skipped"
            for w in s["awards"].values():
                if w.get("status") == "waiting":
                    w["status"] = "skipped"
            msg = f"Skipped: Pingwin won't add {cur} for {s['name']}."
        log.info("Attendance payout for %s %s by %s", s["name"], a["state"], by)
        await self.post_card(key, s)
        store.save(STATE, state)
        return msg

    async def post_recap(self, s: dict[str, Any]) -> None:
        channel = self.bot.text_channel(getattr(self.cfg, "recap_channel", None) or self.cfg.channel)
        if channel is None:
            return
        cur = self.cfg.currency or "Frumples"
        lines = []
        for uid in s["attendees"]:
            a = s["awards"].get(uid, {})
            note = f" +{a['amount']}" if a.get("status") == "paid" else ""
            lines.append(f"<@{uid}>{note}")
        failed = [u for u, a in s["awards"].items() if a.get("status") == "failed"]
        embed = discord.Embed(
            title=f"📋 {s['name']}: {len(s['attendees'])} came",
            description=" · ".join(lines)[:3900],
            color=discord.Color.from_rgb(88, 166, 255),
        )
        if self.cfg.payout != "off":
            if failed:
                err = s["awards"][failed[0]].get("error", "")
                embed.set_footer(
                    text=f"Couldn't add {cur} for {len(failed)} ({err}). A mod can retry on the dashboard."
                )
            else:
                embed.set_footer(text=f"{cur} added in UnbelievaBoat. Thanks for coming!")
        try:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("Attendance: couldn't post the recap: %s", e)

    # ----- changes by mods (commands and dashboard) -------------------------
    async def change(self, key: str, uid: str, action: str) -> str:
        """add/remove someone, or pay whoever's unpaid. Works during and after the event."""
        async with self._one_at_a_time():
            return await self._change(key, uid, action)

    async def _change(self, key: str, uid: str, action: str) -> str:
        guild = self.bot.home_guild
        state = store.load(STATE)
        s = state.get("sessions", {}).get(key)
        if s is None or guild is None:
            return "I can't find that event."
        if s.get("finalized") and getattr(self.bot, "files_old", False):
            return OLD_FILES
        if action == "add":
            if uid in s["removed"]:
                s["removed"].remove(uid)
            if uid not in s["added"]:
                s["added"].append(uid)
        elif action == "remove":
            if uid in s["added"]:
                s["added"].remove(uid)
            if uid not in s["removed"]:
                s["removed"].append(uid)
        msg = "Done."
        waiting = s.get("approval", {}).get("state")
        if s.get("finalized") and waiting in ("waiting", "skipped"):
            s["attendees"] = attendees(s, self.cfg.min_minutes, s["ended_at"])
            amounts = awards_for(
                s["attendees"], s.get("creator_id"), s.get("amount", self.cfg.amount), self.cfg.host_bonus
            )
            for u in [u for u in s["awards"] if u not in amounts and s["awards"][u].get("status") != "paid"]:
                del s["awards"][u]
            for u, amount in amounts.items():
                s["awards"].setdefault(
                    u, {"amount": amount, "status": "waiting" if waiting == "waiting" else "skipped"}
                )
            cur = self.cfg.currency or "Frumples"
            if waiting == "waiting":
                msg = f"Done. Pingwin pays {cur} once a mod presses Pay on the card."
                if action == "pay":  # the dashboard's Pay: the same as the card's
                    store.save(STATE, state)
                    return await self._decide(key, "pay", "a mod on the dashboard")
            else:
                msg = f"Done. A mod skipped this event's payout, so Pingwin adds no {cur} for it."
            await self.post_card(key, s)
            store.save(STATE, state)
            return msg
        if s.get("finalized"):
            before = set(s.get("attendees", []))
            s["attendees"] = attendees(s, self.cfg.min_minutes, s["ended_at"])
            now_in = set(s["attendees"])
            cur = self.cfg.currency or "Frumples"
            if action == "add" and uid in now_in - before or action == "pay":
                targets = (
                    awards_for([uid], s.get("creator_id"), s.get("amount", self.cfg.amount), self.cfg.host_bonus)
                    if action == "add"
                    else {u: a["amount"] for u, a in s["awards"].items() if a.get("status") == "failed"}
                )
                await self.pay(guild, s, targets)
                bad = [u for u in targets if s["awards"][u]["status"] == "failed"]
                msg = f"Couldn't add {cur}: {s['awards'][bad[0]]['error']}" if bad else f"{cur} added."
            elif action == "remove" and uid in before - now_in:
                a = s["awards"].get(uid)
                if a and a.get("status") == "paid" and self.cfg.payout != "off":
                    try:
                        await add_to_unbelievaboat(
                            self._http(),
                            self.bot.features.secret("UNBELIEVABOAT_TOKEN"),
                            guild.id,
                            uid,
                            -int(a["amount"]),
                            self.cfg.balance,
                            f"Pingwin: removed from {s['name']}",
                        )
                        a["status"] = "taken back"
                        msg = f"Removed and took back {a['amount']} {cur}."
                        await self.post_payouts(s, {uid: int(a["amount"])}, taken_back=True)
                    except (PayoutError, aiohttp.ClientError, TimeoutError) as e:
                        msg = f"Removed, but couldn't take the {cur} back: {e}"
                else:
                    s["awards"].pop(uid, None)
        store.save(STATE, state)
        return msg

    def recent(self, days: int = 30) -> list[tuple[str, dict[str, Any]]]:
        cutoff = time.time() - days * 86400
        sessions = store.load(STATE).get("sessions", {})
        return sorted(
            ((k, s) for k, s in sessions.items() if s["started_at"] >= cutoff), key=lambda kv: -kv[1]["started_at"]
        )

    async def event_autocomplete(self, interaction: discord.Interaction, current: str):
        cur = current.casefold()
        out = []
        for k, s in self.recent(30):
            when = datetime.fromtimestamp(s["started_at"], tz=UTC).astimezone(self.bot.features.tz)
            name = f"{s['name']} · {when:%b %d}" + ("" if s.get("finalized") else " (now)")
            if cur in name.casefold():
                out.append(app_commands.Choice(name=name[:100], value=k))
        return out[:25]

    async def _mod(self, interaction: discord.Interaction) -> bool:
        if self.bot.is_mod(interaction.user):
            return True
        await interaction.response.send_message("Only mods can change attendance.", ephemeral=True)
        return False

    def _pick(self, event: str | None) -> str | None:
        recent = self.recent(30)
        if event:
            return event if any(k == event for k, _ in recent) else None
        return recent[0][0] if recent else None

    @app_commands.command(name="add", description="Count someone as attending an event (mods)")
    @app_commands.autocomplete(event=event_autocomplete)
    async def add(self, interaction: discord.Interaction, member: discord.Member, event: str | None = None) -> None:
        if not await self._mod(interaction):
            return
        key = self._pick(event)
        if key is None:
            await interaction.response.send_message("No recent event found.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        msg = await self.change(key, str(member.id), "add")
        log.info("%s added %s to attendance for %s", interaction.user, member, key)
        await interaction.followup.send(f"{member.mention}: {msg}", ephemeral=True)

    @app_commands.command(name="remove", description="Take someone off an event's attendance (mods)")
    @app_commands.autocomplete(event=event_autocomplete)
    async def remove(self, interaction: discord.Interaction, member: discord.Member, event: str | None = None) -> None:
        if not await self._mod(interaction):
            return
        key = self._pick(event)
        if key is None:
            await interaction.response.send_message("No recent event found.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        msg = await self.change(key, str(member.id), "remove")
        log.info("%s removed %s from attendance for %s", interaction.user, member, key)
        await interaction.followup.send(f"{member.mention}: {msg}", ephemeral=True)

    @app_commands.command(name="code", description="Get the check-in code for an event happening now (host or mods)")
    async def code(self, interaction: discord.Interaction) -> None:
        running = [(k, s) for k, s in self.recent(1) if not s.get("finalized")]
        uid = str(interaction.user.id)
        mine = [(k, s) for k, s in running if self.bot.is_mod(interaction.user) or s.get("creator_id") == uid]
        if not mine:
            await interaction.response.send_message("No event of yours is running right now.", ephemeral=True)
            return
        lines = [
            f"**{s['name']}**: code **{s['code']}**" if s.get("code") else f"**{s['name']}**: no code needed"
            for _, s in mine
        ]
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @app_commands.command(name="history", description="Events someone came to recently")
    async def history(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        who = member or interaction.user
        uid = str(who.id)
        went = [s for _, s in self.recent(KEEP_DAYS) if s.get("finalized") and uid in s.get("attendees", [])]
        if not went:
            await interaction.response.send_message(
                f"No events on record for {who.mention} yet.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        lines = [f"<t:{int(s['started_at'])}:d> **{s['name']}**" for s in went[:10]]
        await interaction.response.send_message(
            f"{who.mention} came to **{len(went)}** event(s) in the last {KEEP_DAYS} days:\n" + "\n".join(lines),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


async def setup(bot: Pingwin) -> None:
    bot.add_dynamic_items(CheckInButton, PayoutButton)
    await bot.add_cog(Attendance(bot))
