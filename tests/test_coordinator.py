"""Simulates two PCs sharing one status channel to check the takeover rules end to end."""

import asyncio
import itertools
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord
import pytest

from pingwin import failover
from pingwin.config import FailoverConfig, Node
from pingwin.failover import CATCH_UP_TICK, WARMUP_SECONDS, Coordinator
from pingwin.syncthing import FolderSync

BOT_USER_ID = 1


class Clock:
    def __init__(self):
        self.now = datetime(2026, 10, 18, 20, 0, tzinfo=UTC)

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


class FakeMessage:
    _ids = itertools.count(100)

    def __init__(self, channel, content, clock):
        self.id = next(self._ids)
        self.channel, self.content, self.clock = channel, content, clock
        self.author = SimpleNamespace(id=BOT_USER_ID)
        self.created_at, self.edited_at = clock.now, None

    async def edit(self, content):
        self.content, self.edited_at = content, self.clock.now
        return self

    async def delete(self):
        self.channel.messages.remove(self)


class FakeChannel:
    def __init__(self, clock):
        self.clock, self.messages = clock, []

    async def send(self, content, **_):
        msg = FakeMessage(self, content, self.clock)
        self.messages.append(msg)
        return msg

    async def history(self, limit):
        snapshot = list(reversed(self.messages[-limit:]))
        await asyncio.sleep(0)  # let the other PC run in between, like real network calls
        for m in snapshot:
            yield m


def status(channel):
    from pingwin.failover import HEADER

    return [m for m in channel.messages if m.content.startswith(HEADER)]


def make_pc(name, channel):
    bot = SimpleNamespace(
        config=SimpleNamespace(failover=FailoverConfig(True, 99, 30, 120, pcs=("BTM-NOVA", "FRIEND-PC"))),
        node=Node(name),
        user=SimpleNamespace(id=BOT_USER_ID),
        gateway_connected=True,
        dispatch=lambda *a: None,
    )
    coord = Coordinator(bot)

    async def channel_lookup(_):
        return channel

    coord._channel = channel_lookup
    coord.sync = None  # what SyncThing on this PC says (None: no SyncThing, so the 3-minute wait)

    async def folder_sync():
        return coord.sync

    coord._folder_sync = folder_sync

    async def pause(_):
        await asyncio.sleep(0)  # these tests move the clock themselves

    coord._pause = pause
    return coord


def hand_over(main, backup):
    """What happens within a few seconds: main asks, the backup stops and hands over, main answers."""
    run(main.tick())
    assert backup.active and not main.active
    run(backup.tick())
    assert not backup.active and not main.active
    run(main.tick())
    assert main.active and not backup.active


@pytest.fixture
def world(monkeypatch):
    clock = Clock()
    start = clock.now
    monkeypatch.setattr(discord.utils, "utcnow", lambda: clock.now)
    # Each PC's own clocks (monotonic and wall) follow the simulated time too.
    monkeypatch.setattr(
        failover,
        "time",
        SimpleNamespace(
            monotonic=lambda: (clock.now - start).total_seconds() + 1000,
            time=lambda: clock.now.timestamp(),
        ),
    )
    channel = FakeChannel(clock)
    return clock, channel, make_pc("BTM-NOVA", channel), make_pc("FRIEND-PC", channel)


def run(*coros):
    async def go():
        for c in coros:
            await c

    asyncio.run(go())


def test_starts_quiet_until_first_check(world):
    _, _, main, backup = world
    assert not main.active and not backup.active


def wait_for_takeback(clock, main, backup):
    """Tick both PCs every 30 s until main takes the job back; returns how long that took."""
    waited = 0
    while not main.active:
        clock.advance(30)
        waited += 30
        run(main.tick(), backup.tick())
        assert not (main.active and backup.active)  # never both, at every step
        if not backup.active:
            run(main.tick())  # just handed over
        assert waited <= WARMUP_SECONDS + 60
    return waited


def ticks_until_active(clock, pc, limit=300):
    """Tick one PC every 30 s until it's active; returns how many seconds that took."""
    for waited in range(0, limit, 30):
        run(pc.tick())
        if pc.active:
            return waited
        clock.advance(30)
    raise AssertionError(f"{pc.bot.node.name} never became active")


def test_main_preferred_backup_covers_outage(world):
    clock, channel, main, backup = world

    run(backup.tick())  # backup starts first and claims the empty job
    assert backup.active

    run(main.tick(), backup.tick())  # main comes online: waits for SyncThing before taking it back
    assert backup.active and not main.active
    assert wait_for_takeback(clock, main, backup) == WARMUP_SECONDS  # then takes it back, backup steps aside
    assert main.active and not backup.active

    for _ in range(3):  # main keeps checking in; backup keeps waiting
        clock.advance(30)
        run(main.tick(), backup.tick())
    assert main.active and not backup.active

    clock.advance(30)  # main's internet drops: no more check-ins
    run(backup.tick())
    assert not backup.active
    clock.advance(100)  # >120s since main's last check-in
    run(backup.tick())
    assert backup.active and backup.leader == "FRIEND-PC"

    run(main.tick(), backup.tick())  # main is back, but its state/ files may be behind: wait again
    assert backup.active and not main.active
    assert wait_for_takeback(clock, main, backup) == WARMUP_SECONDS
    assert main.active and not backup.active
    assert len(status(channel)) == 1


def test_simultaneous_start_converges_to_one(world):
    clock, channel, main, backup = world

    # Both read the empty channel before either posts, so both post a status message.
    async def both():
        await asyncio.gather(main.tick(), backup.tick())

    asyncio.run(both())
    assert not (main.active and backup.active)
    clock.advance(30)
    run(main.tick(), backup.tick())
    clock.advance(30)
    run(main.tick(), backup.tick())
    assert main.active and not backup.active
    assert len(status(channel)) == 1


def entries(channel):
    """Each PC's line in the status channel (not the status message itself)."""
    return [m for m in channel.messages if failover.parse_tagged(m.content, failover._CHECKIN_LINE)]


def test_each_pc_keeps_one_line_that_says_when_it_goes_quiet(world, monkeypatch):
    clock, channel, main, backup = world
    start = clock.now
    monkeypatch.setattr(failover.time, "monotonic", lambda: (clock.now - start).total_seconds() + 1000)

    async def run(minutes, pcs):
        for _ in range(int(minutes * 2)):
            for pc in pcs:
                await pc.tick()
            clock.advance(30)

    async def go():
        await run(1, [main, backup])
        (line,) = entries(channel)
        assert line.content.startswith("🛟 **FRIEND-PC** (backup #1) is on standby")
        assert status(channel)[0].content.startswith("🐧 **Pingwin status**: **BTM-NOVA** (main PC) is answering")
        await run(40, [main, backup])  # still checking in
        assert main.checkins and main.quiet == [] and len(channel.messages) == 2
        checked_in = failover.last_checkin(line)
        await run(80, [main])  # the backup PC goes quiet: its own line says so
        (line,) = entries(channel)
        assert line.content.startswith("⚠️ **FRIEND-PC** (backup #1) hasn't checked in since")
        assert failover.last_checkin(line) == checked_in  # editing it didn't count as a check-in
        assert main.quiet == ["FRIEND-PC"] and len(channel.messages) == 2
        backup._checked_in = None  # it comes back (restarted)
        await run(10, [main, backup])
        (line,) = entries(channel)
        assert line.content.startswith("🛟 **FRIEND-PC**") and main.quiet == []
        await run(120, [main])  # a second outage: the same line again, no new messages
        assert entries(channel)[0].content.startswith("⚠️") and len(channel.messages) == 2

    asyncio.run(go())


def test_old_alerts_and_duplicate_lines_are_tidied_away(world, monkeypatch):
    """Before 0.51 every outage added an alert message, and a PC that had been on standby left its own line."""
    clock, channel, main, backup = world
    start = clock.now
    monkeypatch.setattr(failover.time, "monotonic", lambda: (clock.now - start).total_seconds() + 1000)

    def old_line(pc):
        return f'{failover.CHECKIN_HEADER}\n**{pc}** is on standby and ready to take over.\n-# backup:{{"node":"{pc}"}}'

    async def go():
        await channel.send(old_line("FRIEND-PC"))  # an older duplicate
        for _ in range(3):
            await channel.send(
                f'{failover.ALERT_HEADER}\n✅ **FRIEND-PC** checked in again.\n-# alert:{{"node":"FRIEND-PC"}}'
            )
        await channel.send(old_line("BTM-NOVA"))  # main's own line from when it was on standby
        await channel.send(old_line("FRIEND-PC"))
        await main.tick()
        assert len(channel.messages) == 2  # the status message and FRIEND-PC's newest line
        (line,) = entries(channel)
        assert "FRIEND-PC" in line.content
        await backup.tick()  # the backup's next check-in rewrites its line the new way
        assert entries(channel)[0].content.startswith("🛟 **FRIEND-PC** (backup #1)") and len(channel.messages) == 2

    asyncio.run(go())


def test_clock_skew_does_not_cause_takeover(world, monkeypatch):
    """A backup whose clock runs fast must not think the main PC's fresh check-ins are old."""
    clock, channel, main, backup = world
    skew = {"v": 0}
    monkeypatch.setattr(discord.utils, "utcnow", lambda: clock.now + timedelta(seconds=skew["v"]))
    for _ in range(10):
        skew["v"] = 0
        run(main.tick())
        clock.advance(15)
        skew["v"] = 150  # the backup PC's clock is 2.5 minutes fast
        run(backup.tick())
        clock.advance(15)
        assert main.active and not backup.active
    assert len(status(channel)) == 1


def test_slow_clock_backup_still_takes_over(world, monkeypatch):
    """...and a backup whose clock runs slow still notices when the main PC stops checking in."""
    clock, channel, main, backup = world
    skew = {"v": 0}
    monkeypatch.setattr(discord.utils, "utcnow", lambda: clock.now + timedelta(seconds=skew["v"]))
    run(main.tick())
    skew["v"] = -600  # ten minutes slow
    clock.advance(30)  # main goes quiet
    assert ticks_until_active(clock, backup) == 150  # first tick after 120 s without check-ins, by its own clock


def test_returning_main_waits_while_backup_checks_in(world):
    clock, channel, main, backup = world
    run(backup.tick())
    assert backup.active
    clock.advance(30)
    run(main.tick())  # main returns: doesn't grab the job (and re-send what backup already sent)
    assert backup.active and not main.active
    for _ in range(4):
        clock.advance(30)
        run(main.tick(), backup.tick())
    main.bot.gateway_connected = False  # main's connection drops for a moment: the warm-up starts over
    run(main.tick())
    main.bot.gateway_connected = True
    assert wait_for_takeback(clock, main, backup) == WARMUP_SECONDS + 30  # the first tick back starts the clock


def test_main_waking_from_sleep_warms_up_again(world):
    clock, channel, main, backup = world
    run(main.tick(), backup.tick())
    assert main.active
    clock.advance(600)  # main PC asleep for 10 minutes; backup covers
    for _ in range(5):
        run(backup.tick())
        clock.advance(30)
    assert backup.active
    run(main.tick(), backup.tick())  # wakes up: standby first, even though it's been running a long time
    assert backup.active and not main.active
    assert wait_for_takeback(clock, main, backup) == WARMUP_SECONDS


def test_main_takes_over_at_once_from_a_quiet_backup(world):
    """Warm-up only applies to a backup that's still answering; a dead one is replaced as before."""
    clock, channel, main, backup = world
    run(backup.tick())  # ...and then the backup stops too
    clock.advance(30)
    assert ticks_until_active(clock, main) == 150 < WARMUP_SECONDS  # 120 s of silence, not the 3-minute warm-up


def test_main_takes_back_as_soon_as_syncthing_catches_up(world):
    clock, channel, main, backup = world
    run(backup.tick())
    assert backup.active
    main.sync = FolderSync(False, "SyncThing has 2 files to bring over", 3600, (600.0,))
    clock.advance(30)
    run(main.tick(), backup.tick())  # main is back, but the backup's last changes are still on their way
    assert backup.active and not main.active
    assert main.catching_up and main.waiting_for == "SyncThing has 2 files to bring over"
    main.sync = FolderSync(True, "", 3600, (605.0,))  # ...and now they're here
    clock.advance(CATCH_UP_TICK)
    hand_over(main, backup)
    assert main.waiting_for == "" and not main.catching_up and len(status(channel)) == 1


def test_main_takes_back_at_once_when_the_backup_pc_is_off(world):
    """This morning's case: the backup PC is off, so nothing can arrive from it. Don't wait 2 minutes."""
    clock, channel, main, backup = world
    run(backup.tick())  # the backup was answering, then its PC went to sleep
    clock.advance(30)
    main.sync = FolderSync(True, "", 64, ())  # SyncThing has been up a minute and found no other PC
    run(main.tick())
    assert not main.active  # it may still be answering: asked it to hand over
    clock.advance(60)
    run(main.tick())
    assert not main.active
    clock.advance(31)  # no answer, and by now it must have gone silent by itself
    assert not backup.active
    run(main.tick())
    assert main.active


def test_a_backup_that_went_quiet_long_ago_is_replaced_at_once(world):
    clock, channel, main, backup = world
    run(backup.tick())
    clock.advance(600)
    main.sync = FolderSync(True, "", 64, ())
    run(main.tick())
    assert main.active


def test_a_backup_on_an_older_version_cant_hand_over(world):
    """Before 0.54 a PC steps aside only when it sees another name in the status message."""
    clock, channel, main, backup = world
    run(channel.send(f'{failover.HEADER}: old words\n-# lease:{{"node":"FRIEND-PC"}}'))
    main.sync = FolderSync(True, "", 3600, (600.0,))
    run(main.tick())
    assert main.active and '"node":"BTM-NOVA"' in status(channel)[0].content


def test_main_waits_while_syncthing_looks_for_the_backup(world):
    clock, channel, main, backup = world
    run(backup.tick())
    main.sync = FolderSync(True, "", 20, ())  # SyncThing only just started
    run(main.tick(), backup.tick())
    assert backup.active and not main.active and "looking for the other PCs" in main.waiting_for
    main.sync = FolderSync(True, "", 22, (2.0,))  # found it; give it a moment to swap file lists
    clock.advance(CATCH_UP_TICK)
    run(main.tick(), backup.tick())
    assert backup.active and not main.active
    main.sync = FolderSync(True, "", 35, (15.0,))
    clock.advance(CATCH_UP_TICK)
    hand_over(main, backup)


def test_backup_hands_over_the_moment_main_asks(world):
    clock, channel, main, backup = world
    run(backup.tick())
    main.sync = FolderSync(True, "", 3600, (600.0,))
    clock.advance(30)
    before = status(channel)[0].content
    run(main.tick())
    asked = status(channel)[0].content
    assert backup.active and not main.active and '"ask":"BTM-NOVA"' in asked

    async def go():
        backup.lease_edited("hello")  # not a status message
        backup.lease_edited(before)  # its own check-in
        assert not backup._wake.is_set()
        backup.lease_edited(asked)  # Discord tells the backup that main is asking
        assert backup._wake.is_set()
        await asyncio.wait_for(backup.sleep(30), 1)  # so it doesn't wait out its 30 seconds...
        await backup.tick()  # ...and hands over straight away
        assert not backup.active and not main.active
        main.lease_edited(status(channel)[0].content)
        assert main._wake.is_set()
        await main.tick()
        assert main.active
        backup.lease_edited(status(channel)[0].content)  # on standby: nothing to do
        assert not backup._wake.is_set()

    asyncio.run(go())


def test_it_stops_the_moment_another_pc_has_the_job(world):
    clock, channel, main, backup = world
    run(backup.tick())
    backup.lease_edited(f'{failover.HEADER}\n-# lease:{{"node":"BTM-NOVA"}}')
    assert not backup.active and backup._wake.is_set()


def test_standby_checks_often_only_while_catching_up(world):
    clock, channel, main, backup = world
    run(backup.tick())
    run(main.tick())  # no SyncThing: the 3-minute wait, at the usual pace
    assert not main.active and main.waiting_for and not main.catching_up
    main.sync = FolderSync(False, "SyncThing is syncing", 3600, (600.0,))
    run(main.tick())
    assert main.catching_up
    run(backup.tick())
    assert not backup.catching_up  # the answering PC isn't waiting for anything


def test_a_broken_syncthing_check_falls_back_to_the_wait(world):
    clock, channel, main, backup = world
    run(backup.tick())

    async def broken():
        raise RuntimeError("surprise")

    main._folder_sync = broken
    run(main.tick(), backup.tick())  # main comes back; the check fails, so it doesn't count as caught up
    assert backup.active and not main.active
    assert wait_for_takeback(clock, main, backup) == WARMUP_SECONDS
