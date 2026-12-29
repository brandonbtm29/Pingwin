"""Keeps exactly one Pingwin in charge when several PCs run it.

Every PC connects to Discord, but only the *active* one answers buttons and
commands. The others wait on *standby* and stay quiet.

The active PC checks in by editing a status message in a mod-only channel
(the "lease"). Every other listed PC has one line of its own in that channel too:
standby PCs refresh theirs every 30 minutes, and the active PC marks a PC's line
when it stops checking in. So the channel holds one entry per PC.

If check-ins stop for `takeover_after_seconds` (PC off, internet down, crashed), the next PC in `[failover] pcs`
takes over. Each PC further down the list waits that long again, so it only steps in when the ones before it don't.
A PC earlier in the list takes the job back as soon as SyncThing says its copy of the shared folder has caught up
with what the backup wrote (see files_caught_up).

Two PCs never answer at once, as far as Discord allows (it has no real lock):
* The answering PC goes silent by itself once ALIVE_SHARE of takeover_after_seconds passes without a check-in that
  worked, before anyone else may take over. Time asleep counts, so a laptop that wakes up is on standby until it
  has looked at the status message.
* A PC taking over writes its name, waits a moment, and reads the message again before it answers.
* A PC taking the job back asks for it in the status message. The answering PC stops, then hands it over. If it
  doesn't reply, the PC waits until that one must have gone silent.

A lease counts as gone quiet when this PC has seen the very same check-in for that long by its own monotonic clock.
The PCs' clocks are never compared, so it doesn't matter if they disagree.

A laptop (PINGWIN_LAPTOP in its .env) sleeps and travels, so it stays silent whenever it can't tell who's answering.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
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
ALIVE_SHARE = 0.75  # the answering PC goes silent after this share of takeover_after_seconds without a check-in
SETTLE = 5  # after writing its name, a PC taking over waits this long and reads the message again before answering
READ_AGE = 10  # what was read longer ago than this is too old to act on (this PC slept, or Discord is slow)
SYNC_CHECK_EVERY = 5 * 60  # how often a laptop on standby checks that its shared files are up to date


@dataclass(frozen=True)
class Lease:
    node: str
    renewed_at: datetime  # Discord's timestamp of the last check-in
    beat: str = ""  # new at every check-in, so an edit by another PC doesn't count as one ("" before 0.54)
    sync: str = ""  # the start of that PC's SyncThing device ID, to tell whose files to wait for
    ask: str = ""  # the PC asking to take the job back
    granted: bool = False  # handed over by the PC that was answering

    def age(self, now: datetime) -> float:
        """For display only: compares another PC's clock with Discord's. Takeover decisions use the
        coordinator's own monotonic measurement instead (see should_lead)."""
        return (now - self.renewed_at).total_seconds()


def render_lease(
    node: Node,
    role: str,
    active_since: datetime,
    now: datetime,
    *,
    beat: str = "",
    sync: str = "",
    granted: bool = False,
) -> str:
    data: dict[str, str] = {"node": node.name}
    if beat:
        data["beat"] = beat
    if sync:
        data["sync"] = sync
    if granted:
        data["granted"] = "1"
    return (  # starts with HEADER: that's how every version finds it
        f"{HEADER}: **{node.name}** ({role}) is answering, since <t:{int(active_since.timestamp())}:f> · "
        f"checked in <t:{int(now.timestamp())}:R>. If this stops updating, a backup takes over.\n"
        f"-# lease:{json.dumps(data, separators=(',', ':'))}"
    )


def render_ask(content: str, pc: str, held: datetime) -> str:
    """The status message with a request to hand the job to `pc`. Everything else stays, including the time of the
    answering PC's own last check-in (held), since this edit changes the message's timestamp."""
    match = _LEASE_LINE.search(content)
    data = json.loads(match.group(1)) | {"ask": pc, "held": held.isoformat()}
    return f"{content[: match.start()]}-# lease:{json.dumps(data, separators=(',', ':'))}"


def parse_lease(content: str, renewed_at: datetime) -> Lease | None:
    match = _LEASE_LINE.search(content)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
        if data.get("held"):
            renewed_at = datetime.fromisoformat(data["held"])
        return Lease(
            node=str(data["node"]),
            renewed_at=renewed_at,
            beat=str(data.get("beat") or ""),
            sync=str(data.get("sync") or ""),
            ask=str(data.get("ask") or ""),
            granted=bool(data.get("granted")),
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def render_checkin(node: Node, version: str, now: datetime, role: str = "backup") -> str:
    """A standby PC's entry, written by that PC every 30 minutes."""
    data = {"node": node.name} | ({"laptop": "1"} if node.laptop else {})
    payload = json.dumps(data, separators=(",", ":"))
    return (
        f"🛟 **{node.name}** ({role}) is on standby, ready to take over · Pingwin {version} · "
        f"checked in <t:{int(now.timestamp())}:R>\n"
        f"-# backup:{payload}"
    )


def render_quiet(pc: str, role: str, last: datetime | None, laptop: bool = False) -> str:
    """A PC's entry once it stops checking in, written by the answering PC. Its last check-in is kept in the tag,
    since editing the message changes its timestamp."""
    data: dict[str, str] = {"node": pc, "quiet": "1"}
    if last is not None:
        data["last"] = last.isoformat()
    if laptop:
        data["laptop"] = "1"
        when = f" Last check-in <t:{int(last.timestamp())}:R>." if last is not None else ""
        return (
            f"💤 **{pc}** ({role}) is asleep or away, so it can't take over right now.{when}\n"
            f"-# backup:{json.dumps(data, separators=(',', ':'))}"
        )
    since = f"since <t:{int(last.timestamp())}:R>" if last is not None else "lately"
    return (
        f"⚠️ **{pc}** ({role}) hasn't checked in {since}. If it's off or asleep, or Pingwin isn't running on it, "
        "it can't take over right now.\n"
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


def files_caught_up(sync: FolderSync | None, online_for: float, resumed: bool, holder: str = "") -> tuple[bool, str]:
    """Has this PC's copy of the shared folder caught up, so it can take the job back? Returns (yes, what it's
    still waiting for).

    sync: what SyncThing on this PC says (None: it couldn't tell, so wait WARMUP_SECONDS).
    online_for: seconds this PC has been online without a gap.
    resumed: it came back from a gap (asleep, internet down), so SyncThing connections from before then may be
    dead and don't count.
    holder: the start of the answering PC's SyncThing device ID. When the folder is shared with it directly, its
    connection is the one that counts: another PC may not have its latest changes.
    """
    if online_for >= WARMUP_SECONDS:
        return True, ""
    if sync is None:
        return False, f"waiting {WARMUP_SECONDS // 60} minutes for shared files to sync"
    if not sync.idle:
        return False, sync.waiting_for
    known = holder and holder in sync.devices
    ages = [age for dev, age in sync.connected if dev == holder] if known else sync.peers
    peers = [age for age in ages if not resumed or age <= online_for]
    if any(age < SYNC_SETTLE for age in peers):
        return False, "SyncThing just connected to another PC and is checking for new files"
    if peers:
        return True, ""  # connected, file lists swapped, and nothing left to download
    searched = min(sync.uptime, online_for) if resumed else sync.uptime
    if searched >= FIND_PEERS:
        return True, ""  # it isn't connected to send anything, so there's nothing to wait for
    return False, "SyncThing is looking for the " + ("PC that was answering" if known else "other PCs")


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
    if quiet_for > cfg.takeover_wait(me.name, lease.node):
        return True  # the active PC went quiet, and so did the PCs that go before this one
    # We're earlier in the list: take it back, but only once our copy of state/ has caught up.
    return caught_up and cfg.rank(me.name) < cfg.rank(lease.node)


class Coordinator:
    def __init__(self, bot: Pingwin) -> None:
        self.bot = bot
        # Single-PC mode is always active, except on a laptop: failover being off may be a mistake or old settings.
        self._active = not bot.config.failover.active and not bot.node.laptop
        self.active_since: datetime | None = None
        self.leader: str | None = bot.node.name if self._active else None
        self._last_renewed: tuple[float, float] | None = None  # when our last check-in that worked began (_clock)
        self.last_lease: Lease | None = None  # the most recent check-in we saw (ours or another PC's)
        self._warned_channel = False
        self._announced = False  # log the first decision even if it matches the starting state
        self._checked_in: float | None = None  # time.monotonic() of our last standby check-in
        self._active_from: float | None = None  # time.monotonic() when we became active (alerts wait a bit)
        self._last_watch: float = 0.0
        self.checkins: dict[str, datetime] = {}  # other PCs' latest check-ins (Discord's timestamps)
        self.quiet: list[str] = []  # PCs that haven't checked in lately
        self.away: list[str] = []  # ...and laptops, which are expected to sleep
        # The check-in as last seen (the PC and its beat, or the message and Discord's edit time), and
        # time.monotonic() when it last changed: one that stays the same for long enough has gone quiet.
        self._lease_seen: tuple | None = None
        self._lease_changed_at = 0.0
        self._online_since: float | None = None  # time.monotonic() since we've been reaching Discord without a gap
        self._last_online: tuple[float, float] | None = None  # (time.monotonic(), time.time()) of the last scan
        self._resumed = False  # we've been offline since starting (asleep, internet down)
        self.waiting_for = ""  # while waiting to take the job back: what for (shown on the dashboard)
        self._check_soon = False  # look again in a few seconds: waiting for SyncThing, or for a handover
        self._asked: tuple[str, tuple[float, float], float] | None = None  # see _ask
        self._wake = asyncio.Event()  # set when another PC takes the job or hands it over: check now
        self._folder_sync = lambda: syncthing.folder_sync(data_dir())
        self._sync_id = ""  # the start of this PC's SyncThing device ID, once known
        self._sync_id_tried: float | None = None
        self.files_old = False  # answering on a laptop whose shared files may be out of date
        self._in_sync_at: float | None = None  # laptop: time.monotonic() when its files were last known up to date
        self._sync_checked: float | None = None

    # ----- clocks --------------------------------------------------------
    def _mono(self) -> float:
        return time.monotonic()

    def _clock(self) -> tuple[float, float]:
        return self._mono(), time.time()

    def _since(self, then: tuple[float, float]) -> float:
        """Seconds since `then` (_clock), including time asleep: on some systems the monotonic clock stops then."""
        mono, wall = self._clock()
        return max(mono - then[0], wall - then[1])

    async def _pause(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    # ----- are we answering? ---------------------------------------------
    @property
    def active(self) -> bool:
        """Whether this PC answers right now. False as soon as its last check-in is too old, even if nothing has
        run since (it just woke up): by then another PC may have taken over."""
        return self._active and not self._lapsed()

    def _lapsed(self) -> bool:
        if self._last_renewed is None:
            return False  # no status message to keep up (a single PC)
        return self._since(self._last_renewed) > self.bot.config.failover.takeover_after_seconds * ALIVE_SHARE

    def _check_stale(self) -> None:
        """Step down if we haven't been able to check in for too long."""
        if self._active and self._lapsed():
            self._set_active(False, "couldn't check in for a while (asleep or offline); a backup may have taken over")

    async def after_error(self) -> None:
        self._went_offline()  # couldn't reach Discord properly: catch up again before taking the job back
        self._check_stale()

    # ----- one check -----------------------------------------------------
    async def tick(self) -> None:
        cfg = self.bot.config.failover
        me = self.bot.node
        self._check_stale()
        if not cfg.active:
            off = "failover has no status channel" if cfg.missing_channel else "failover is off"
            self._alone(off)
            return
        if not self.bot.gateway_connected:
            self._went_offline()
            return

        channel = await self._channel(cfg.status_channel_id)
        if channel is None:
            # Misconfigured: answering (possibly twice) beats going silent, except on a laptop.
            self._alone("status channel unavailable")
            return

        began = self._clock()
        messages, checkins, stale = await self._scan(channel)
        current = messages[0] if messages else None
        lease = parse_lease(current.content, current.edited_at or current.created_at) if current else None
        now = discord.utils.utcnow()
        online_for = self._note_online()
        first_look = self._lease_seen is None
        quiet_for = self._lease_quiet_for(current, lease)
        self.waiting_for, self._check_soon = "", False

        if lease is None:
            # Nobody has ever claimed it, or someone deleted the message: then the answering PC posts a new one.
            hurry = self._active or (first_look and not me.laptop)
            if not hurry and quiet_for <= cfg.takeover_wait(me.name, None):
                self._set_active(False, "there's no status message; giving the other PCs a chance to post one")
                return
            if self._active:
                await self._renew(channel, messages, checkins, stale, began, now)
            else:
                await self._claim(channel, current, began, now, "no one else is active")
            return

        if lease.node.casefold() == me.name.casefold():
            if lease.ask and cfg.rank(lease.ask) < cfg.rank(me.name):
                await self._hand_over(current, lease.ask, now)
            elif self._active or (lease.granted and self._asked_lately()):
                await self._renew(channel, messages, checkins, stale, began, now)
            else:  # ours from before a restart, or from before we slept
                await self._claim(channel, current, began, now, "no one else is active")
            return

        # Another PC has it. Stop before anything else.
        self.leader, self.last_lease = lease.node, lease
        self._set_active(False, f"{lease.node} is active")
        if quiet_for > cfg.takeover_wait(me.name, lease.node):
            old = self._files_may_be_old()
            if old and not me.old_files_ok:
                self.waiting_for = f"its shared files may be older than what {lease.node} last wrote"
            else:
                await self._claim(channel, current, began, now, f"took over from {lease.node} (it went quiet)", old)
                return
        elif cfg.rank(me.name) < cfg.rank(lease.node):
            # A backup is answering and we're back: ask SyncThing whether its changes have reached us.
            caught_up, why, sync = await self._caught_up(online_for, lease.sync)
            if should_lead(lease, me, quiet_for, cfg, caught_up=caught_up):
                reason = f"took over from {lease.node} (this PC is earlier in the list)"
                if not lease.beat or await self._ask(current, lease):  # before 0.54 it doesn't know how to hand over
                    await self._claim(channel, current, began, now, reason)
                    return
            else:
                self.waiting_for = why
                self._check_soon = sync is not None  # SyncThing can say when: keep asking
        elif me.laptop:
            await self._watch_files(lease, quiet_for)
        await self._check_in(channel, checkins, now)

    def _alone(self, why: str) -> None:
        """There's no status message to go by. A PC answers on its own; a laptop doesn't risk it."""
        self._last_renewed = None
        if self.bot.node.laptop:
            self.leader = None
            self._set_active(False, f"{why}, so this laptop can't tell who's answering")
            return
        self._set_active(True, f"{why} (single PC)")
        self.leader = self.bot.node.name

    # ----- taking, keeping and handing over the job ------------------------
    async def _write(self, channel, current, now: datetime) -> str:
        """Put this PC's name in the status message. Returns the new beat."""
        beat = uuid.uuid4().hex[:8]
        me = self.bot.node
        role = self.bot.config.failover.describe(me.name)
        content = render_lease(me, role, self.active_since or now, now, beat=beat, sync=self._sync_id)
        if current is None:
            await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
        else:
            await current.edit(content=content)
        return beat

    async def _claim(
        self, channel, current, began: tuple[float, float], now: datetime, reason: str, old: bool = False
    ) -> None:
        """Take the job: write our name, wait, and answer only if it's still there. If two PCs do this at once,
        the last to write wins and the other sees that."""
        self._set_active(False, "taking over")
        self._check_soon = True  # if it doesn't work out, look again soon
        if self._since(began) > READ_AGE:
            return
        self.active_since = None
        await self._learn_sync_id()
        beat = await self._write(channel, current, now)
        # A write that took long may have landed on top of another PC's: give that one time to notice.
        slow = self._since(began) > READ_AGE
        await self._pause(self.bot.config.failover.heartbeat_seconds + SETTLE if slow else SETTLE)
        messages, checkins, stale = await self._scan(channel)
        lease = parse_lease(messages[0].content, now) if messages else None
        if lease is None or lease.beat != beat or lease.ask:
            return
        if self._since(began) > self.bot.config.failover.takeover_after_seconds * ALIVE_SHARE:
            return
        self._check_soon = False
        self.files_old = old
        await self._answering(channel, messages, checkins, stale, began, now, reason)
        if old:
            log.warning("This laptop's shared files may be out of date, so Pingwin pays nobody until they're synced")

    async def _renew(self, channel, messages, checkins, stale, began: tuple[float, float], now: datetime) -> None:
        """Check in: we're answering, or the PC that was has just handed us the job."""
        if self._since(began) > READ_AGE:
            self._check_soon = True
            return
        await self._learn_sync_id()
        if self.files_old and not await self._files_behind():
            self.files_old = False
            log.info("Shared files are in sync again")
        if self.active_since is None:
            self.active_since = now
        await self._write(channel, messages[0] if messages else None, now)
        if self._lapsed():  # the write took so long that another PC may have taken over: start again
            self._check_stale()
            self._check_soon = True
            return
        await self._answering(channel, messages, checkins, stale, began, now, "handed over by the other PC")

    async def _answering(self, channel, messages, checkins, stale, began, now: datetime, reason: str) -> None:
        for extra in messages[1:]:  # tidy duplicates left by a race
            await extra.delete()
        if self.active_since is None:
            self.active_since = now
        self._asked = None
        self._last_renewed = began
        self.leader = self.bot.node.name
        self.last_lease = Lease(self.bot.node.name, now)
        self._set_active(True, reason)
        await self._watch_backups(channel, checkins, stale, now)

    async def _ask(self, current: discord.Message, lease: Lease) -> bool:
        """Ask the answering PC to hand over the job. Returns True once it must have gone silent by itself (it's
        off or asleep), so this PC can take the job without an answer."""
        cfg, me = self.bot.config.failover, self.bot.node.name
        self._check_soon = True
        self.waiting_for = f"asked {lease.node} to hand over"
        if lease.ask and lease.ask.casefold() != me.casefold() and cfg.rank(lease.ask) < cfg.rank(me):
            return False  # a PC that goes before this one is asking already
        if lease.ask.casefold() != me.casefold() or self._asked is None or self._asked[0] != lease.beat:
            edited = await current.edit(content=render_ask(current.content, me, lease.renewed_at))
            # Both times are Discord's, so no PC's clock is involved.
            at = getattr(edited, "edited_at", None)
            self._asked = (lease.beat, self._clock(), (at - lease.renewed_at).total_seconds() if at else 0.0)
        _, asked_at, silent = self._asked
        return silent + (self._mono() - asked_at[0]) > cfg.takeover_after_seconds

    def _asked_lately(self) -> bool:
        """Whether a handover to this PC answers its own request from just now. An older one doesn't count: another
        PC may be taking over because this one didn't react."""
        limit = self.bot.config.failover.takeover_after_seconds * ALIVE_SHARE
        return self._asked is not None and self._since(self._asked[1]) < limit

    async def _hand_over(self, current: discord.Message, pc: str, now: datetime) -> None:
        """A PC earlier in the list is ready to take the job back: stop answering, and only then hand it over."""
        self._set_active(False, f"handing over to {pc}")
        role = self.bot.config.failover.describe(pc)
        await current.edit(content=render_lease(Node(pc), role, now, now, beat=uuid.uuid4().hex[:8], granted=True))
        self.leader = pc

    # ----- shared files ----------------------------------------------------
    async def _sync_status(self) -> FolderSync | None:
        try:
            sync = await asyncio.wait_for(self._folder_sync(), READ_AGE / 2)
        except Exception:  # never let this keep us from taking the job back: wait the old way instead
            log.exception("Couldn't check SyncThing; waiting %d minutes instead", WARMUP_SECONDS // 60)
            return None
        if sync is not None and sync.me:
            self._sync_id = sync.me
        return sync

    async def _learn_sync_id(self) -> None:
        if self._sync_id or (self._sync_id_tried is not None and self._mono() - self._sync_id_tried < SYNC_CHECK_EVERY):
            return
        self._sync_id_tried = self._mono()
        await self._sync_status()

    async def _caught_up(self, online_for: float, holder: str) -> tuple[bool, str, FolderSync | None]:
        sync = await self._sync_status()
        caught_up, why = files_caught_up(sync, online_for, self._resumed, holder)
        return caught_up, why, sync

    async def _files_behind(self, holder: str = "") -> bool:
        """Whether this PC's shared files could be missing changes, as far as SyncThing knows."""
        sync = await self._sync_status()
        if sync is None or not sync.idle:
            return True
        ages = [age for dev, age in sync.connected if dev == holder or holder not in sync.devices]
        return not any(age >= SYNC_SETTLE for age in ages)

    async def _watch_files(self, lease: Lease, quiet_for: float) -> None:
        """A laptop on standby: note every few minutes whether its files are in step with the answering PC's, so it
        knows whether it can trust them if that PC goes quiet."""
        if quiet_for > self.bot.config.failover.heartbeat_seconds * 2:
            return  # nothing new to learn from a PC that may be off
        if self._sync_checked is not None and self._mono() - self._sync_checked < SYNC_CHECK_EVERY:
            return
        if await self._files_behind(lease.sync):
            self._in_sync_at = None  # look again at the next check
            return
        self._in_sync_at = self._sync_checked = self._mono()

    def _files_may_be_old(self) -> bool:
        """For a laptop about to take over: were its files in step with the PC that went quiet, until about when it
        did? Not if the laptop was asleep or offline then."""
        if not self.bot.node.laptop:
            return False
        return self._in_sync_at is None or self._lease_changed_at - self._in_sync_at > SYNC_CHECK_EVERY * 2

    # ----- being online ----------------------------------------------------
    def _note_online(self) -> float:
        """Called after each successful look at the status channel. Returns how long this PC has been online
        without a gap long enough for a backup to have taken over (asleep, internet down)."""
        clock = self._clock()
        if self._last_online is not None:
            if self._since(self._last_online) > self.bot.config.failover.heartbeat_seconds * 2 + 10:
                self._went_offline()
        self._last_online = clock
        if self._online_since is None:
            self._online_since = clock[0]
        return clock[0] - self._online_since

    def _went_offline(self) -> None:
        """We couldn't reach Discord for a while: catch up on shared files again before taking the job back."""
        if self._online_since is not None:
            self._resumed = True
        self._online_since = None
        self._in_sync_at = self._sync_checked = None

    @property
    def catching_up(self) -> bool:
        """On standby and about to take the job, so check often."""
        return self._check_soon and not self.active

    async def sleep(self, seconds: float) -> None:
        """Wait until the next check: `seconds`, every few seconds while about to take the job, or no longer than
        it takes Discord to tell us that another PC took the job from us or handed it to us."""
        if self.catching_up:
            seconds = min(seconds, CATCH_UP_TICK)
        try:
            await asyncio.wait_for(self._wake.wait(), seconds)
        except TimeoutError:
            pass
        self._wake.clear()

    def lease_edited(self, content: str) -> None:
        """The status message was edited (Discord tells every PC at once). If another PC took the job from us, stop
        now. If one is asking for it, or has handed it to us, check now instead of at our next check-in."""
        lease = parse_lease(content, discord.utils.utcnow())
        if lease is None:
            return
        mine = lease.node.casefold() == self.bot.node.name.casefold()
        if self._active and not mine:
            log.info("%s took over the status message; checking now", lease.node)
            self._set_active(False, f"{lease.node} took over")
            self._wake.set()
        elif mine and ((self._active and lease.ask) or (not self._active and lease.granted)):
            self._wake.set()

    def _lease_quiet_for(self, current: discord.Message | None, lease: Lease | None) -> float:
        """Seconds since the last new check-in, by this PC's monotonic clock."""
        if current is None:
            seen: tuple = ("no status message",)
        elif lease is not None and lease.beat:
            seen = (lease.node, lease.beat)
        else:
            seen = (current.id, current.edited_at or current.created_at)
        if seen != self._lease_seen:
            self._lease_seen, self._lease_changed_at = seen, self._mono()
        return self._mono() - self._lease_changed_at

    async def _check_in(self, channel, checkins: dict[str, discord.Message], now: datetime) -> None:
        """On standby: refresh this PC's check-in message every 30 minutes."""
        if self._checked_in is not None and self._mono() - self._checked_in < CHECKIN_EVERY:
            return
        from . import __version__

        content = render_checkin(self.bot.node, __version__, now, self.bot.config.failover.describe(self.bot.node.name))
        mine = next((m for name, m in checkins.items() if name.casefold() == self.bot.node.name.casefold()), None)
        try:
            if mine is None:
                await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
            else:
                await mine.edit(content=content)
            self._checked_in = self._mono()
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
            self._active_from = self._mono()
        if self._mono() - self._last_watch < 300:
            return
        self._last_watch = self._mono()
        mine = [m for name, m in checkins.items() if name.casefold() == me.casefold()]
        for m in [*stale, *mine]:  # this PC's line is the status message while it answers
            try:
                await m.delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as e:
                log.warning("Couldn't tidy the status channel: %s", e)
                break
        if self._mono() - self._active_from < CHECKIN_EVERY + 300:
            return  # give the backups a full round to check in after we take over
        gone = quiet_pcs(list(cfg.pcs), me, self.checkins, now)
        laptops = {n.casefold() for n, m in checkins.items() if entry_data(m.content).get("laptop")}
        self.away = [pc for pc in gone if pc.casefold() in laptops]  # normal for a laptop
        quiet = [pc for pc in gone if pc not in self.away]
        for pc in self.quiet:
            if pc not in quiet:
                log.info("Backup %s checked in again", pc)
        self.quiet = quiet
        try:
            for pc in gone:
                entry = next((m for name, m in checkins.items() if name.casefold() == pc.casefold()), None)
                if entry is not None and entry_data(entry.content).get("quiet"):
                    continue  # already marked
                last = self.checkins.get(pc) or next(
                    (t for n, t in self.checkins.items() if n.casefold() == pc.casefold()), None
                )
                content = render_quiet(pc, cfg.describe(pc), last, laptop=pc in self.away)
                if entry is None:
                    await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
                else:
                    await entry.edit(content=content)
                if pc not in self.away:
                    log.warning("Backup %s hasn't checked in", pc)
        except discord.HTTPException as e:
            log.warning("Couldn't mark a quiet backup: %s", e)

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
        if value == self._active and self._announced:
            return
        self._announced = True
        changed = value != self._active
        self._active = value
        if value:
            log.info("ACTIVE on %s: %s", self.bot.node.name, reason)
            if changed:
                self.bot.dispatch("pingwin_active")
        else:
            self.active_since = None
            self._active_from = None
            self._last_renewed = None
            self.files_old = False
            log.info("STANDBY on %s: %s", self.bot.node.name, reason)
            if changed:
                self.bot.dispatch("pingwin_standby")
