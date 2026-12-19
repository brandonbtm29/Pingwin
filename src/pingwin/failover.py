"""Keeps exactly one Pingwin in charge when several PCs run it.

Every PC connects to Discord, but only the *active* one answers buttons and
commands. The others wait on *standby* and stay quiet.

The active PC checks in by editing a status message in a mod-only channel
(the "lease"). Every other listed PC has one line of its own in that channel too:
standby PCs refresh theirs every 30 minutes, and the active PC marks a PC's line
when it stops checking in. So the channel holds one entry per PC.

If check-ins stop for `takeover_after_seconds` (PC off, internet down,
crashed), the next PC in `[failover] pcs` takes over. A PC
earlier in that list takes the job back as soon as SyncThing says its copy of
the shared folder has caught up with what the backup wrote (see
files_caught_up), and the backup steps aside the moment it sees that.

A lease counts as gone quiet when this PC has seen the very same message,
unedited, for `takeover_after_seconds` by its own monotonic clock. The PCs'
clocks are never compared, so it doesn't matter if they disagree.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import discord

from . import syncthing
from .config import FailoverConfig, Node, data_dir
from .syncthing import FolderSync

if TYPE_CHECKING:
    from .bot import Pingwin

log = logging.getLogger("pingwin.failover")

HEADER = "🐧 **Pingwin status**"
_LEASE_LINE = re.compile(r"^-# lease:(\{.*\})\s*$", re.MULTILINE)
HISTORY_SCAN = 50

# Each PC other than the answering one has one line (its "entry"): standby PCs refresh theirs every 30 minutes, so
# admins can see the backups are alive, and the answering PC marks one that goes quiet. Found by the tag line.
CHECKIN_HEADER = "🛟 **Pingwin backup check-in**"  # how entries started before 0.51
_CHECKIN_LINE = re.compile(r"^-# backup:(\{.*\})\s*$", re.MULTILINE)
ALERT_HEADER = "⚠️ **Pingwin backup alert**"  # separate alert messages, before 0.51: tidied away
CHECKIN_EVERY = 30 * 60
QUIET_AFTER = 65 * 60  # two missed check-ins (plus a little slack) before an alert
# A PC that comes back (started, woke up, internet back) takes the job back from a lower-ranked PC that's still
# checking in as soon as SyncThing has delivered what that PC wrote to state/ (see files_caught_up). If SyncThing
# can't tell us, it waits this long online instead. It's also the longest it ever waits.
WARMUP_SECONDS = 3 * 60
SYNC_SETTLE = 10  # a fresh SyncThing connection gets this long to swap file lists before "nothing to download" counts
FIND_PEERS = 60  # with no other PC connected, how long SyncThing gets to find one before there's nothing to wait for
CATCH_UP_TICK = 5  # seconds between checks while waiting to take the job back


@dataclass(frozen=True)
class Lease:
    node: str
    renewed_at: datetime  # Discord's timestamp of the last check-in

    def age(self, now: datetime) -> float:
        """For display only: compares another PC's clock with Discord's. Takeover decisions use the
        coordinator's own monotonic measurement instead (see should_lead)."""
        return (now - self.renewed_at).total_seconds()


def render_lease(node: Node, role: str, active_since: datetime, now: datetime) -> str:
    payload = json.dumps({"node": node.name}, separators=(",", ":"))
    return (  # starts with HEADER: that's how every version finds it
        f"{HEADER}: **{node.name}** ({role}) is answering, since <t:{int(active_since.timestamp())}:f> · "
        f"checked in <t:{int(now.timestamp())}:R>. If this stops updating, a backup takes over.\n"
        f"-# lease:{payload}"
    )


def parse_lease(content: str, renewed_at: datetime) -> Lease | None:
    match = _LEASE_LINE.search(content)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
        return Lease(node=str(data["node"]), renewed_at=renewed_at)
    except (ValueError, KeyError, TypeError):
        return None


def render_checkin(node: Node, version: str, now: datetime, role: str = "backup") -> str:
    """A standby PC's entry, written by that PC every 30 minutes."""
    payload = json.dumps({"node": node.name}, separators=(",", ":"))
    return (
        f"🛟 **{node.name}** ({role}) is on standby, ready to take over · Pingwin {version} · "
        f"checked in <t:{int(now.timestamp())}:R>\n"
        f"-# backup:{payload}"
    )


def render_quiet(pc: str, role: str, last: datetime | None) -> str:
    """A PC's entry once it stops checking in, written by the answering PC. Its last check-in is kept in the tag,
    since editing the message changes its timestamp."""
    data: dict[str, str] = {"node": pc, "quiet": "1"}
    if last is not None:
        data["last"] = last.isoformat()
    since = f"since <t:{int(last.timestamp())}:R>" if last is not None else "lately"
    return (
        f"⚠️ **{pc}** ({role}) hasn't checked in {since}. If it's off or asleep, or Pingwin isn't running on it, "
        "there's no backup right now.\n"
        f"-# backup:{json.dumps(data, separators=(',', ':'))}"
    )


def entry_data(content: str) -> dict:
    match = _CHECKIN_LINE.search(content or "")
    if not match:
        return {}
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def last_checkin(msg: discord.Message) -> datetime:
    """When a PC last checked in, from its entry: when the PC itself last wrote it (Discord's timestamp), or the
    time kept in the tag once the answering PC marked it quiet."""
    last = entry_data(msg.content).get("last")
    if last:
        try:
            return datetime.fromisoformat(last)
        except ValueError:
            pass
    return msg.edited_at or msg.created_at


def parse_tagged(content: str, line: re.Pattern) -> str | None:
    """The PC name in a check-in or alert message's hidden tag line."""
    match = line.search(content or "")
    if not match:
        return None
    try:
        return str(json.loads(match.group(1))["node"])
    except (ValueError, KeyError, TypeError):
        return None


def quiet_pcs(pcs: list[str], me: str, checkins: dict[str, datetime], now: datetime) -> list[str]:
    """Listed PCs (other than this one) whose last check-in is missing or too old."""
    out = []
    for pc in pcs:
        if pc.casefold() == me.casefold():
            continue
        last = next((t for name, t in checkins.items() if name.casefold() == pc.casefold()), None)
        if last is None or (now - last).total_seconds() > QUIET_AFTER:
            out.append(pc)
    return out


def files_caught_up(sync: FolderSync | None, online_for: float, resumed: bool) -> tuple[bool, str]:
    """Has this PC's copy of the shared folder caught up, so it can take the job back? Returns (yes, what it's
    still waiting for).

    sync: what SyncThing on this PC says (None: it couldn't tell, so wait WARMUP_SECONDS).
    online_for: seconds this PC has been online without a gap.
    resumed: it came back from a gap (asleep, internet down), so SyncThing connections from before then may be
    dead and don't count.
    """
    if online_for >= WARMUP_SECONDS:
        return True, ""
    if sync is None:
        return False, f"waiting {WARMUP_SECONDS // 60} minutes for shared files to sync"
    if not sync.idle:
        return False, sync.waiting_for
    peers = [age for age in sync.peers if not resumed or age <= online_for]
    if any(age < SYNC_SETTLE for age in peers):
        return False, "SyncThing just connected to another PC and is checking for new files"
    if peers:
        return True, ""  # connected, file lists swapped, and nothing left to download
    searched = min(sync.uptime, online_for) if resumed else sync.uptime
    if searched >= FIND_PEERS:
        return True, ""  # no other PC is connected to send anything, so there's nothing to wait for
    return False, "SyncThing is looking for the other PCs"


def should_lead(
    lease: Lease | None, me: Node, quiet_for: float, cfg: FailoverConfig, *, caught_up: bool = True
) -> bool:
    """Decide whether this PC should be the active one.

    quiet_for: how long this PC has seen the lease go without a check-in, by its own monotonic clock.
    caught_up: this PC's shared files have synced (files_caught_up), so it can take the job back.
    """
    if lease is None:
        return True  # nobody has ever claimed it
    if lease.node.casefold() == me.name.casefold():
        return True  # it's us: keep renewing
    if quiet_for > cfg.takeover_after_seconds:
        return True  # the active PC went quiet
    # We're earlier in the list: take it back, but only once our copy of state/ has caught up.
    return caught_up and cfg.rank(me.name) < cfg.rank(lease.node)


class Coordinator:
    def __init__(self, bot: Pingwin) -> None:
        self.bot = bot
        self.active = not bot.config.failover.active  # single-PC mode is always active
        self.active_since: datetime | None = None
        self.leader: str | None = bot.node.name if self.active else None
        self._last_renewed: float | None = None  # time.monotonic()
        self.last_lease: Lease | None = None  # the most recent check-in we saw (ours or another PC's)
        self._warned_channel = False
        self._announced = False  # log the first decision even if it matches the starting state
        self._checked_in: float | None = None  # time.monotonic() of our last standby check-in
        self._active_from: float | None = None  # time.monotonic() when we became active (alerts wait a bit)
        self._last_watch: float = 0.0
        self.checkins: dict[str, datetime] = {}  # other PCs' latest check-ins (Discord's timestamps)
        self.quiet: list[str] = []  # PCs that haven't checked in lately
        # The lease message as last seen, (message id, Discord's edit time), and time.monotonic() when it last
        # changed: a lease that stays exactly the same for takeover_after_seconds has gone quiet.
        self._lease_seen: tuple[int, datetime] | None = None
        self._lease_changed_at = 0.0
        self._online_since: float | None = None  # time.monotonic() since we've been reaching Discord without a gap
        self._last_online: tuple[float, float] | None = None  # (time.monotonic(), time.time()) of the last scan
        self._resumed = False  # we've been offline since starting (asleep, internet down)
        self.waiting_for = ""  # while waiting to take the job back: what for (shown on the dashboard)
        self._check_soon = False  # ...and SyncThing can tell us when it's done, so check every few seconds
        self._wake = asyncio.Event()  # set when another PC takes the job from us: check now (see lease_edited)
        self._folder_sync = lambda: syncthing.folder_sync(data_dir())

    async def tick(self) -> None:
        cfg = self.bot.config.failover
        if not cfg.active:
            off = "failover has no status channel" if cfg.missing_channel else "failover is off"
            self._set_active(True, f"{off} (single PC)")
            self.leader = self.bot.node.name
            return
        if not self.bot.gateway_connected:
            self._went_offline()
            self._check_stale()
            return

        channel = await self._channel(cfg.status_channel_id)
        if channel is None:
            # Misconfigured: answering (possibly twice) beats going silent.
            self._set_active(True, "status channel unavailable")
            return

        messages, checkins, stale = await self._scan(channel)
        current = messages[0] if messages else None
        lease = parse_lease(current.content, current.edited_at or current.created_at) if current else None
        now = discord.utils.utcnow()
        online_for = self._note_online()
        quiet_for = self._lease_quiet_for(current)
        caught_up, self.waiting_for, self._check_soon = True, "", False
        me = self.bot.node.name
        if (
            lease is not None
            and lease.node.casefold() != me.casefold()
            and cfg.rank(me) < cfg.rank(lease.node)
            and quiet_for <= cfg.takeover_after_seconds
        ):  # a backup is answering and we're back: ask SyncThing whether its changes have reached us
            try:
                sync = await self._folder_sync()
            except Exception:  # never let this keep us from taking the job back: wait the old way instead
                log.exception("Couldn't check SyncThing; waiting %d minutes instead", WARMUP_SECONDS // 60)
                sync = None
            caught_up, why = files_caught_up(sync, online_for, self._resumed)
            self.waiting_for = "" if caught_up else why
            self._check_soon = not caught_up and sync is not None  # SyncThing can say when: keep asking

        if should_lead(lease, self.bot.node, quiet_for, cfg, caught_up=caught_up):
            if not self.active or self.active_since is None:
                self.active_since = now
            content = render_lease(self.bot.node, cfg.describe(self.bot.node.name), self.active_since, now)
            if current is None:
                await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
            else:
                await current.edit(content=content)
                for extra in messages[1:]:  # tidy duplicates left by a race
                    await extra.delete()
            self._last_renewed = time.monotonic()
            self.leader = self.bot.node.name
            self.last_lease = Lease(self.bot.node.name, now)
            if lease is None or lease.node.casefold() == self.bot.node.name.casefold():
                reason = "no one else is active"
            elif quiet_for > cfg.takeover_after_seconds:
                reason = f"took over from {lease.node} (it went quiet)"
            else:
                reason = f"took over from {lease.node} (this PC is earlier in the list)"
            self._set_active(True, reason)
            await self._watch_backups(channel, checkins, stale, now)
        else:
            assert lease is not None
            self.leader = lease.node
            self.last_lease = lease
            reason = f"{lease.node} is active"
            if self.waiting_for:
                reason += f"; this PC takes over once its shared files are in sync ({self.waiting_for})"
            self._set_active(False, reason)
            await self._check_in(channel, checkins, now)

    def _note_online(self) -> float:
        """Called after each successful look at the status channel. Returns how long this PC has been online
        without a gap long enough for a backup to have taken over (asleep, internet down)."""
        mono, wall = time.monotonic(), time.time()
        if self._last_online is not None:
            gap = max(mono - self._last_online[0], wall - self._last_online[1])  # monotonic may skip sleep
            if gap > self.bot.config.failover.heartbeat_seconds * 2 + 10:
                self._went_offline()
        self._last_online = (mono, wall)
        if self._online_since is None:
            self._online_since = mono
        return mono - self._online_since

    def _went_offline(self) -> None:
        """We couldn't reach Discord for a while: catch up on shared files again before taking the job back."""
        if self._online_since is not None:
            self._resumed = True
        self._online_since = None

    @property
    def catching_up(self) -> bool:
        """On standby, waiting for SyncThing to finish before taking the job back."""
        return self._check_soon and not self.active

    async def sleep(self, seconds: float) -> None:
        """Wait until the next check: `seconds`, every few seconds while catching up to take the job back, or
        no longer than it takes Discord to tell us another PC has taken the job from us."""
        if self.catching_up:
            seconds = min(seconds, CATCH_UP_TICK)
        try:
            await asyncio.wait_for(self._wake.wait(), seconds)
        except TimeoutError:
            pass
        self._wake.clear()

    def lease_edited(self, content: str) -> None:
        """The status message was edited (Discord tells every PC at once). If another PC took the job from us,
        check now and step aside, instead of answering alongside it until our next check-in."""
        lease = parse_lease(content, discord.utils.utcnow())
        if self.active and lease is not None and lease.node.casefold() != self.bot.node.name.casefold():
            log.info("%s took over the status message; checking now", lease.node)
            self._wake.set()

    def _lease_quiet_for(self, current: discord.Message | None) -> float:
        """Seconds the lease message has stayed exactly the same, by this PC's monotonic clock."""
        seen = (current.id, current.edited_at or current.created_at) if current else None
        if seen != self._lease_seen:
            self._lease_seen, self._lease_changed_at = seen, time.monotonic()
        return time.monotonic() - self._lease_changed_at

    async def _check_in(self, channel, checkins: dict[str, discord.Message], now: datetime) -> None:
        """On standby: refresh this PC's check-in message every 30 minutes."""
        if self._checked_in is not None and time.monotonic() - self._checked_in < CHECKIN_EVERY:
            return
        from . import __version__

        content = render_checkin(self.bot.node, __version__, now, self.bot.config.failover.describe(self.bot.node.name))
        mine = next((m for name, m in checkins.items() if name.casefold() == self.bot.node.name.casefold()), None)
        try:
            if mine is None:
                await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
            else:
                await mine.edit(content=content)
            self._checked_in = time.monotonic()
            log.info("Backup check-in from %s", self.bot.node.name)
        except discord.HTTPException as e:
            log.warning("Couldn't post this PC's backup check-in: %s", e)

    async def _watch_backups(
        self, channel, checkins: dict[str, discord.Message], stale: list[discord.Message], now: datetime
    ) -> None:
        """On the answering PC: keep one entry per PC (tidy old alerts, duplicates and our own entry), and mark a
        listed PC's entry when it stops checking in. It goes back to normal when that PC checks in again."""
        cfg = self.bot.config.failover
        me = self.bot.node.name
        self.checkins = {name: last_checkin(m) for name, m in checkins.items() if name.casefold() != me.casefold()}
        if self._active_from is None:
            self._active_from = time.monotonic()
        if time.monotonic() - self._last_watch < 300:
            return
        self._last_watch = time.monotonic()
        mine = [m for name, m in checkins.items() if name.casefold() == me.casefold()]
        for m in [*stale, *mine]:  # this PC's line is the status message while it answers
            try:
                await m.delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as e:
                log.warning("Couldn't tidy the status channel: %s", e)
                break
        if time.monotonic() - self._active_from < CHECKIN_EVERY + 300:
            return  # give the backups a full round to check in after we take over
        quiet = quiet_pcs(list(cfg.pcs), me, self.checkins, now)
        for pc in self.quiet:
            if pc not in quiet:
                log.info("Backup %s checked in again", pc)
        self.quiet = quiet
        try:
            for pc in quiet:
                entry = next((m for name, m in checkins.items() if name.casefold() == pc.casefold()), None)
                if entry is not None and entry_data(entry.content).get("quiet"):
                    continue  # already marked
                last = self.checkins.get(pc) or next(
                    (t for n, t in self.checkins.items() if n.casefold() == pc.casefold()), None
                )
                content = render_quiet(pc, cfg.describe(pc), last)
                if entry is None:
                    await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
                else:
                    await entry.edit(content=content)
                log.warning("Backup %s hasn't checked in", pc)
        except discord.HTTPException as e:
            log.warning("Couldn't mark a quiet backup: %s", e)

    def _check_stale(self) -> None:
        """Step down if we haven't been able to check in for too long."""
        limit = self.bot.config.failover.takeover_after_seconds
        if self.active and self._last_renewed is not None and time.monotonic() - self._last_renewed > limit:
            self._set_active(False, "couldn't check in with Discord; a backup has likely taken over")

    async def after_error(self) -> None:
        self._went_offline()  # couldn't reach Discord properly: catch up again before taking the job back
        self._check_stale()

    async def _channel(self, channel_id: int | None) -> discord.abc.Messageable | None:
        if channel_id is None:
            return None
        channel = self.bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden):
                channel = None
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            if not self._warned_channel:
                log.error(
                    "Failover status channel %s not found or not a text channel; check config.toml",
                    channel_id,
                )
                self._warned_channel = True
            return None
        self._warned_channel = False
        return channel

    async def _scan(self, channel: discord.abc.Messageable):
        """Pingwin's messages in the status channel: lease messages (oldest first; the oldest is the real one),
        each PC's entry (the newest, by name), and what's left to tidy: older duplicate entries and the separate
        alert messages from before 0.51."""
        status: list[discord.Message] = []
        checkins: dict[str, discord.Message] = {}
        stale: list[discord.Message] = []
        async for m in channel.history(limit=HISTORY_SCAN):  # newest first
            if not (self.bot.user and m.author.id == self.bot.user.id):
                continue
            if m.content.startswith(HEADER):
                status.append(m)
            elif m.content.startswith(ALERT_HEADER):
                stale.append(m)
            elif name := parse_tagged(m.content, _CHECKIN_LINE):
                if any(n.casefold() == name.casefold() for n in checkins):
                    stale.append(m)  # an older line for the same PC
                else:
                    checkins[name] = m
        return sorted(status, key=lambda m: m.id), checkins, stale

    async def _status_messages(self, channel: discord.abc.Messageable) -> list[discord.Message]:
        return (await self._scan(channel))[0]

    def _set_active(self, value: bool, reason: str) -> None:
        if value == self.active and self._announced:
            return
        self._announced = True
        changed = value != self.active
        self.active = value
        if value:
            log.info("ACTIVE on %s: %s", self.bot.node.name, reason)
            if changed:
                self.bot.dispatch("pingwin_active")
        else:
            self.active_since = None
            self._active_from = None
            log.info("STANDBY on %s: %s", self.bot.node.name, reason)
            if changed:
                self.bot.dispatch("pingwin_standby")
