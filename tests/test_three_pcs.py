"""Three PCs, one of them a laptop, sharing one status channel in simulated time: they sleep (also halfway through a
request), lose their internet and crash. Nothing here touches Discord; hours pass in a second or two."""

import asyncio
import random
import selectors
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord
import pytest

from pingwin import failover
from pingwin.config import FailoverConfig, Node
from pingwin.failover import Coordinator, parse_lease
from pingwin.syncthing import FolderSync

EPOCH = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
CFG = FailoverConfig(True, 99, 30, 120, pcs=("MAIN", "SECOND", "LAPTOP"))
IDS = {"MAIN": "AAAAAAA", "SECOND": "BBBBBBB", "LAPTOP": "CCCCCCC"}


class SimulatedLoop(asyncio.SelectorEventLoop):
    """An event loop whose clock jumps straight to the next thing to do."""

    def __init__(self):
        self.now = 0.0
        loop = self

        class Jump(selectors.SelectSelector):
            def select(self, timeout=None):
                assert timeout is not None, "everything is waiting for something that never happens"
                loop.now += max(0.0, timeout)
                return super().select(0)

        super().__init__(Jump())

    def time(self):
        return self.now


class Message:
    def __init__(self, server, id_, content):
        self.server, self.id, self.content = server, id_, content
        self.author = SimpleNamespace(id=1)
        self.created_at, self.edited_at = server.utcnow(), None


class View:
    """A message as one PC read it: edits go through that PC's own (possibly sleeping) connection."""

    def __init__(self, pc, msg):
        self.pc, self.msg = pc, msg
        self.id, self.content, self.author = msg.id, msg.content, msg.author
        self.created_at, self.edited_at = msg.created_at, msg.edited_at

    async def edit(self, content):
        def apply():
            self.msg.content, self.msg.edited_at = content, self.pc.server.utcnow()
            self.pc.server.tell(content)

        await self.pc.request(apply)
        return View(self.pc, self.msg)

    async def delete(self):
        messages = self.pc.server.messages
        await self.pc.request(lambda: messages.remove(self.msg) if self.msg in messages else None)


class Server:
    """The status channel on Discord's side."""

    def __init__(self, loop, seed):
        self.loop, self.rng = loop, random.Random(seed)
        self.messages, self.pcs, self.ids = [], [], 100
        self.lose_events = 0.0

    def utcnow(self):
        return EPOCH + timedelta(seconds=self.loop.time())

    def tell(self, content):
        for pc in self.pcs:
            if self.rng.random() >= self.lose_events:
                self.loop.call_later(self.rng.uniform(0.05, 0.8), pc.hear, content)

    def lease(self):
        found = [m for m in self.messages if m.content.startswith(failover.HEADER)]
        return parse_lease(found[0].content, self.utcnow()) if found else None


class PC(Coordinator):
    def __init__(self, server, name, *, laptop=False, old_files_ok=True, skew=0.0):
        self.server, self.name = server, name
        self.asleep = self.offline = False
        self.slept, self.skew = 0.0, skew
        self.task = None
        self.folder = FolderSync(True, "", 9999, (999.0,), IDS[name], tuple(IDS.values()), ())
        bot = SimpleNamespace(
            config=SimpleNamespace(failover=CFG),
            node=Node(name, laptop, old_files_ok),
            user=SimpleNamespace(id=1),
            gateway_connected=True,
            dispatch=lambda *a: None,
        )
        super().__init__(bot)
        self._folder_sync = self.ask_syncthing
        server.pcs.append(self)

    # its own clocks: the monotonic one stops while it's asleep, like on a Mac
    def _mono(self):
        return 1000 + self.server.loop.time() - self.slept

    def _clock(self):
        return self._mono(), EPOCH.timestamp() + self.server.loop.time() + self.skew

    async def _pause(self, seconds):
        """Wait `seconds` of awake time."""
        while seconds > 0 or self.asleep:
            step = min(0.25, seconds) if seconds > 0 else 0.25
            await asyncio.sleep(step)
            if self.asleep:
                self.slept += step
            else:
                seconds -= step

    async def sleep(self, seconds):
        if self.catching_up:
            seconds = min(seconds, failover.CATCH_UP_TICK)
        while seconds > 0 and not self._wake.is_set():
            await self._pause(0.25)
            seconds -= 0.25
        self._wake.clear()

    async def request(self, apply):
        rng = self.server.rng
        await self._pause(rng.uniform(0.05, 0.4))  # asleep in here: it goes out late, after waking up
        if self.offline:
            await self._pause(rng.uniform(1, 10))
            raise OSError("no internet")
        got = apply()
        await self._pause(rng.uniform(0.05, 0.4))  # asleep in here: done, but this PC finds out late
        return got

    async def ask_syncthing(self):
        ups = [p for p in self.server.pcs if p is not self and p.up and not self.offline]
        connected = tuple((IDS[p.name], 999.0) for p in ups)
        f = self.folder
        return FolderSync(f.idle, f.waiting_for, f.uptime, tuple(a for _, a in connected), f.me, f.devices, connected)

    async def history(self, limit):
        for view in await self.request(lambda: [View(self, m) for m in reversed(self.server.messages[-limit:])]):
            yield view

    async def send(self, content, **_):
        def apply():
            self.server.ids += 1
            self.server.messages.append(Message(self.server, self.server.ids, content))

        await self.request(apply)

    async def _channel(self, _):
        return self

    def hear(self, content):
        if self.up and not self.offline:
            self.lease_edited(content)

    @property
    def up(self):
        return self.task is not None and not self.asleep

    @property
    def answers(self):
        return self.up and self.active

    def start(self):
        """Start Pingwin on this PC (again): nothing is remembered from before."""
        keep = (self.asleep, self.offline, self.slept, self.folder)
        super().__init__(self.bot)
        self.asleep, self.offline, self.slept, self.folder = keep
        self._folder_sync = self.ask_syncthing
        self.task = asyncio.ensure_future(self.housekeeping())

    def stop(self):
        self.task.cancel()
        self.task = None

    async def housekeeping(self):
        while True:
            try:
                await self.tick()
            except OSError:
                await self.after_error()
            await self.sleep(30 + self.server.rng.uniform(0, 3))


class World:
    def __init__(self, loop, seed=1, laptop=None):
        self.loop = loop
        self.server = Server(loop, seed)
        self.main = PC(self.server, "MAIN", skew=40)
        self.second = PC(self.server, "SECOND", skew=-90)
        self.laptop = PC(self.server, "LAPTOP", laptop=True, **(laptop or {}))
        self.pcs = [self.main, self.second, self.laptop]
        self.overlap = 0.0  # seconds with more than one PC answering

    def answering(self):
        return [p.name for p in self.pcs if p.answers]

    async def run(self, seconds, until=None):
        """Let time pass, checking all along that at most one PC answers. Returns how long it took."""
        began = self.loop.time()
        while self.loop.time() - began < seconds:
            if until is not None and self.answering() == [until]:
                break
            await asyncio.sleep(0.1)
            if len(self.answering()) > 1:
                self.overlap += 0.1
        else:
            assert until is None, f"{until} isn't answering after {seconds} s, {self.answering()} is"
        return self.loop.time() - began

    async def all_up(self):
        for pc in self.pcs:
            pc.start()
        await self.run(120, until="MAIN")
        await self.run(400)
        assert self.answering() == ["MAIN"]


@pytest.fixture
def simulate(monkeypatch):
    def go(scenario, seed=1, **kw):
        loop = SimulatedLoop()
        world = World(loop, seed, **kw)
        monkeypatch.setattr(discord.utils, "utcnow", world.server.utcnow)

        async def main():
            try:
                await scenario(world)
            finally:
                tasks = [p.task for p in world.pcs if p.task]
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

        try:
            loop.run_until_complete(main())
        finally:
            loop.close()
        return world

    return go


def test_the_laptop_leaves_the_job_to_the_second_pc(simulate):
    """Both have waited equally long when the main PC goes down, but the laptop is third."""

    async def go(w):
        await w.all_up()
        w.main.stop()
        await w.run(240, until="SECOND")
        for _ in range(600):
            await w.run(1)
            assert not w.laptop.answers

    for seed in range(5):
        assert simulate(go, seed).overlap == 0


def test_the_laptop_takes_over_when_both_pcs_are_down_and_hands_back(simulate):
    async def go(w):
        await w.all_up()
        w.main.stop()
        w.second.stop()
        assert await w.run(400, until="LAPTOP") > 240  # after the second PC's turn
        assert not w.laptop.files_old  # it was in step until the end
        await w.run(300)
        w.second.start()
        assert await w.run(60, until="SECOND") < 30
        w.main.start()
        assert await w.run(60, until="MAIN") < 30

    assert simulate(go).overlap == 0


def test_a_laptop_waking_up_doesnt_answer_before_it_has_looked(simulate):
    async def go(w):
        await w.all_up()
        w.main.stop()
        w.second.stop()
        await w.run(400, until="LAPTOP")
        w.laptop.asleep = True
        w.main.start()
        # Asleep, it can't hand over: the main PC waits until the laptop must have gone silent.
        assert await w.run(300, until="MAIN") < 200
        await w.run(600)
        w.laptop.asleep = False
        assert not w.laptop.active  # the moment it wakes, before anything has run
        for _ in range(300):
            await w.run(1)
            assert w.answering() == ["MAIN"]

    assert simulate(go).overlap == 0


def test_a_short_nap_changes_nothing(simulate):
    async def go(w):
        await w.all_up()
        w.main.stop()
        w.second.stop()
        await w.run(400, until="LAPTOP")
        w.laptop.asleep = True
        await w.run(1800)  # nobody else is there to take over
        w.laptop.asleep = False
        assert not w.laptop.active
        await w.run(60, until="LAPTOP")

    assert simulate(go).overlap == 0


def test_cut_off_from_discord_it_goes_silent_before_anyone_takes_over(simulate):
    async def go(w):
        await w.all_up()
        w.main.offline = True  # and the connection doesn't notice
        await w.run(100)
        assert not w.main.active
        await w.run(200, until="SECOND")
        w.main.offline = False
        await w.run(120, until="MAIN")

    assert simulate(go).overlap == 0


def test_old_files_a_laptop_that_slept_through_the_outage(simulate):
    async def outage(w):
        await w.all_up()
        w.laptop.asleep = True
        await w.run(3600)
        w.main.stop()
        w.second.stop()
        await w.run(600)
        w.laptop.asleep = False

    async def takes_over(w):
        await outage(w)
        await w.run(400, until="LAPTOP")
        assert w.laptop.files_old  # so nobody gets paid twice
        w.second.start()
        await w.run(200, until="SECOND")
        assert not w.laptop.files_old

    async def stays_quiet(w):
        await outage(w)
        for _ in range(900):
            await w.run(1)
            assert not w.answering()
        assert "may be older" in w.laptop.waiting_for
        w.second.start()
        await w.run(200, until="SECOND")

    assert simulate(takes_over).overlap == 0
    assert simulate(stays_quiet, laptop={"old_files_ok": False}).overlap == 0


def test_a_laptop_alone_stays_silent_when_failover_is_off_or_the_channel_is_gone():
    def laptop(cfg):
        bot = SimpleNamespace(
            config=SimpleNamespace(failover=cfg),
            node=Node("LAPTOP", laptop=True),
            gateway_connected=True,
            dispatch=lambda *a: None,
        )
        coord = Coordinator(bot)
        assert not coord.active

        async def gone(_):
            return None

        coord._channel = gone
        asyncio.run(coord.tick())
        return coord

    assert not laptop(FailoverConfig(False, None, 30, 120)).active
    assert not laptop(FailoverConfig(True, None, 30, 120)).active
    assert not laptop(CFG).active


def test_someone_deletes_the_status_message(simulate):
    async def go(w):
        await w.all_up()
        w.server.messages.clear()
        for _ in range(300):
            await w.run(1)
            assert w.answering() == ["MAIN"]
        assert w.server.lease().node == "MAIN"

    assert simulate(go).overlap == 0


def test_handing_back_when_discord_doesnt_say_so(simulate):
    """The answering PC may miss the news that the status message changed. It still stops first."""

    async def go(w):
        w.server.lose_events = 1.0
        w.second.start()
        await w.run(200, until="SECOND")
        w.main.start()
        await w.run(200, until="MAIN")
        await w.run(100)

    for seed in range(5):
        assert simulate(go, seed).overlap == 0


def test_starting_together_with_no_status_message(simulate):
    async def go(w):
        w.main.start()
        w.second.start()
        await w.run(300, until="MAIN")
        await w.run(100)
        assert len([m for m in w.server.messages if m.content.startswith(failover.HEADER)]) == 1

    for seed in range(8):
        assert simulate(go, seed).overlap == 0


@pytest.mark.parametrize("seed", range(10))
def test_never_two_at_once_whatever_happens(simulate, seed):
    """Random sleeps, crashes and lost connections for hours, then everything settles on the first PC that's up."""

    async def go(w):
        rng = random.Random(seed)
        for pc in w.pcs:
            pc.start()
        for _ in range(60):
            pc = rng.choice(w.pcs)
            what = rng.choice(["sleep", "net", "crash"])
            if what == "sleep":
                pc.asleep = not pc.asleep
            elif what == "net":
                pc.offline = not pc.offline
            elif pc.task:
                pc.stop()
            else:
                pc.start()
            await w.run(rng.choice([0.3, 2, 8, 35, 95, 130, 260, 500]) * rng.uniform(0.7, 1.3))
        rest = rng.sample(w.pcs, rng.choice([1, 2, 3]))
        for pc in w.pcs:
            pc.asleep = pc.offline = False
            if pc.task and pc not in rest:
                pc.stop()
            elif not pc.task and pc in rest:
                pc.start()
        await w.run(900)
        first = next(p.name for p in w.pcs if p in rest)
        assert w.answering() == [first]

    assert simulate(go, seed).overlap == 0
