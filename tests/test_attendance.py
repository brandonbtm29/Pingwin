"""Attendance: who counts, what they earn, and the UnbelievaBoat call."""

import asyncio
from datetime import UTC, datetime

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from pingwin.cogs import attendance as att
from pingwin.config import parse_config


def session(start=1000.0):
    return {"started_at": start, "seconds": {}, "open": {}, "checked_in": [], "added": [], "removed": []}


def test_threshold():
    assert att.threshold(30, 3 * 3600) == 1800  # long event: the setting
    assert att.threshold(30, 40 * 60) == 1200  # 40-minute event: half of it
    assert att.threshold(30, 4 * 60) == 300  # never less than 5 minutes


def test_who_counts():
    s = session()
    att.voice_join(s, "a", 1000)
    att.voice_leave(s, "a", 1000 + 20 * 60)  # 20 min
    att.voice_join(s, "a", 1000 + 40 * 60)
    att.voice_leave(s, "a", 1000 + 55 * 60)  # +15 = 35 min
    att.voice_join(s, "b", 1000)
    att.voice_leave(s, "b", 1000 + 10 * 60)  # 10 min: not enough
    att.voice_join(s, "c", 1000 + 60 * 60)  # still there at the end: 2h
    s["checked_in"].append("d")
    s["added"].append("e")
    s["removed"].append("c")
    s["ended_at"] = 1000 + 3 * 3600
    assert att.attendees(s, 30, 0) == ["a", "d", "e"]
    s["removed"].clear()
    assert att.attendees(s, 30, 0) == ["a", "c", "d", "e"]


def test_awards_and_keys():
    assert att.awards_for(["a", "b"], "b", 10, 5) == {"a": 10, "b": 15}
    start = datetime(2026, 10, 22, 0, 30, tzinfo=UTC)
    assert att.session_key(123, start) == "123-202610220030"
    assert len(att.new_code()) == 4 and set(att.new_code()) <= set(att.CODE_LETTERS)


def test_feature_settings_parse():
    cfg = parse_config({"attendance": {"enabled": True, "amount": 25, "checkin": "all"}}, require_token=False)
    a = cfg.features.attendance
    assert (a.enabled, a.amount, a.checkin, a.payout, a.balance, a.currency) == (
        True,
        25,
        "all",
        "unbelievaboat",
        "cash",
        "Frumples",
    )
    assert not cfg.features.needs_members  # no privileged intents needed


def test_unbelievaboat_call(monkeypatch):
    seen = {}

    async def patch(request):
        seen["path"] = request.path
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = await request.json()
        if request.headers.get("Authorization") != "good":
            return web.Response(status=401)
        return web.json_response({"cash": 50})

    async def go():
        app = web.Application()
        app.router.add_patch("/api/v1/guilds/{g}/users/{u}", patch)
        async with TestServer(app) as server:
            monkeypatch.setattr(att, "UNB_API", str(server.make_url("/api/v1")))
            async with aiohttp.ClientSession() as http:
                await att.add_to_unbelievaboat(http, "good", 1, "42", 10, "bank", "Pingwin: attended MMM")
                assert seen == {
                    "path": "/api/v1/guilds/1/users/42",
                    "auth": "good",
                    "body": {"bank": 10, "reason": "Pingwin: attended MMM"},
                }
                with pytest.raises(att.PayoutError, match="token"):
                    await att.add_to_unbelievaboat(http, "bad", 1, "42", 10, "cash", "x")

    asyncio.run(go())


def test_a_voice_event_from_start_to_finish(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import discord

    from pingwin import store

    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(att.time, "time", lambda: clock["t"])
    start = datetime.fromtimestamp(clock["t"] - 60, tz=UTC)
    monkeypatch.setattr(att.discord.utils, "utcnow", lambda: datetime.fromtimestamp(clock["t"], tz=UTC))
    vc = SimpleNamespace(voice_states={7: None, 8: None})
    event = SimpleNamespace(
        id=1,
        name="MMM",
        start_time=start,
        end_time=None,
        status=discord.EventStatus.active,
        entity_type=discord.EntityType.voice,
        channel_id=10,
        creator_id=7,
    )
    guild = SimpleNamespace(
        id=99, scheduled_events=[event], get_channel=lambda cid: vc if cid == 10 else None, get_member=lambda uid: None
    )
    cfg = parse_config({"attendance": {"enabled": True, "amount": 10, "host_bonus": 5}}, require_token=False)
    bot = SimpleNamespace(
        features=SimpleNamespace(attendance=cfg.features.attendance, secret=lambda name: ""),
        is_active=True,
        home_guild=guild,
        text_channel=lambda cid: None,
        loop=None,
        get_cog=lambda name: None,
    )

    async def go():
        cog = att.Attendance.__new__(att.Attendance)
        cog.bot, cog.http = bot, None
        await att.Attendance.check.coro(cog)  # event is live: attendance starts
        sessions = store.load(att.STATE)["sessions"]
        ((key, s),) = sessions.items()
        assert sorted(s["open"]) == ["7", "8"] and not s["finalized"]

        clock["t"] += 10 * 60
        vc.voice_states = {7: None}  # 8 leaves after 10 minutes
        await att.Attendance.check.coro(cog)
        clock["t"] += 50 * 60
        vc.voice_states = {}  # everyone's gone...
        await att.Attendance.check.coro(cog)
        assert not store.load(att.STATE)["sessions"][key]["finalized"]
        clock["t"] += 16 * 60  # ...for over 15 minutes, so it's over
        await att.Attendance.check.coro(cog)
        s = store.load(att.STATE)["sessions"][key]
        assert s["finalized"] and s["attendees"] == ["7"]
        assert s["awards"]["7"] == {"amount": 15, "status": "failed", "error": "no UnbelievaBoat token set"}

    asyncio.run(go())


def test_rewards_by_event_name():
    import pytest as _pytest

    from pingwin.config import ConfigError
    from pingwin.features import SECTIONS, to_toml_value

    raw = {
        "attendance": {
            "enabled": True,
            "amount": 10,
            "rewards": [
                {"keywords": ["game day", "tabletop"], "amount": 25},
                {"keywords": ["FFF"], "amount": 0},
                {"keywords": ["MMM"], "amount": "5"},
            ],
        }
    }
    a = parse_config(raw, require_token=False).features.attendance
    assert a.unlisted == "usual" and [r.amount for r in a.rewards] == [25, 0, 5]
    assert att.reward_for("Gameday: Helldivers", "", a) == 25  # joined words and any case match
    assert att.reward_for("Saturday Games", "bring snacks", a) == 10  # "games" alone isn't "game day"
    assert att.reward_for("Saturday Games", "bring a tabletop game", a) == 25  # no row matches the name: description
    assert att.reward_for("December 4th FFF", "", a) is None  # 0 = don't take attendance
    assert att.reward_for("MMM: The Brothers Grimm", "an FFF crossover", a) == 5  # the name wins over the description
    assert att.reward_for("Movie night", "MMM is on", a) == 5  # the description counts when the name matches nothing
    assert att.reward_for("Book club", "", a) == 10  # matches no row: the usual amount
    raw["attendance"]["unlisted"] = "skip"
    assert att.reward_for("Book club", "", parse_config(raw, require_token=False).features.attendance) is None
    plain = parse_config({"attendance": {}}, require_token=False).features.attendance
    assert att.reward_for("Anything", "", plain) == 10  # no rows at all: same as before 0.46

    field = next(f for s in SECTIONS if s["key"] == "attendance" for f in s["fields"] if f["key"] == "rewards")
    rows = to_toml_value(field, [{"keywords": "Game Day, Tabletop", "amount": "25"}, {"keywords": "", "amount": ""}])
    assert rows == [{"keywords": ["Game Day", "Tabletop"], "amount": 25, "voice": []}]  # the empty row is dropped
    ticked = to_toml_value(field, [{"keywords": "MMM", "amount": "10", "voice": ["11", "12", "11", ""]}])
    assert ticked == [{"keywords": ["MMM"], "amount": 10, "voice": [11, 12]}]
    for bad in ("ten", "-5", "2.5"):
        with _pytest.raises(ConfigError):
            to_toml_value(field, [{"keywords": "MMM", "amount": bad}])
        with _pytest.raises(ConfigError):
            parse_config({"attendance": {"rewards": [{"keywords": ["MMM"], "amount": bad}]}}, require_token=False)


def test_each_event_pays_its_own_reward(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import discord

    from pingwin import store

    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(att.time, "time", lambda: clock["t"])
    monkeypatch.setattr(att.discord.utils, "utcnow", lambda: datetime.fromtimestamp(clock["t"], tz=UTC))
    start = datetime.fromtimestamp(clock["t"] - 60, tz=UTC)

    def ev(eid, name, channel_id):
        return SimpleNamespace(
            id=eid,
            name=name,
            description="",
            start_time=start,
            end_time=None,
            status=discord.EventStatus.active,
            entity_type=discord.EntityType.voice,
            channel_id=channel_id,
            creator_id=7,
        )

    rooms = {10: SimpleNamespace(voice_states={7: None, 8: None}), 11: SimpleNamespace(voice_states={7: None})}
    game, fff = ev(1, "Game Day", 10), ev(2, "FFF: Scream", 11)
    guild = SimpleNamespace(id=99, scheduled_events=[game, fff], get_channel=rooms.get, get_member=lambda uid: None)
    cfg = parse_config(
        {
            "attendance": {
                "enabled": True,
                "amount": 10,
                "host_bonus": 5,
                "rewards": [{"keywords": ["game day"], "amount": 25}, {"keywords": ["FFF"], "amount": 0}],
            }
        },
        require_token=False,
    )
    bot = SimpleNamespace(
        features=SimpleNamespace(attendance=cfg.features.attendance, secret=lambda name: ""),
        is_active=True,
        home_guild=guild,
        text_channel=lambda cid: None,
        loop=None,
        get_cog=lambda name: None,
    )

    async def go():
        cog = att.Attendance.__new__(att.Attendance)
        cog.bot, cog.http = bot, None
        await att.Attendance.check.coro(cog)
        await att.Attendance.check.coro(cog)  # a skipped event stays skipped (and is logged once)
        sessions = store.load(att.STATE)["sessions"]
        ((key, s),) = sessions.items()  # only Game Day: FFF is set to 0
        assert s["name"] == "Game Day" and s["amount"] == 25
        assert cog._skipped == {att.session_key(2, start)}

        clock["t"] += 31 * 60
        game.status = discord.EventStatus.completed
        await att.Attendance.check.coro(cog)
        s = store.load(att.STATE)["sessions"][key]
        assert s["finalized"] and sorted(s["attendees"]) == ["7", "8"]
        assert {u: a["amount"] for u, a in s["awards"].items()} == {"7": 30, "8": 25}  # the host gets the bonus too

    asyncio.run(go())


def test_recaps_and_payouts_go_to_their_own_channels(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import discord

    from pingwin import store

    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    sent: dict[int, list] = {1: [], 2: [], 3: []}

    class Room(discord.TextChannel):  # passes isinstance checks without a real Discord connection
        def __init__(self, cid):
            self.cid = cid

        async def send(self, content=None, **kw):
            sent[self.cid].append(kw.get("embed") or content)

    rooms = {cid: Room(cid) for cid in sent}
    paid: list[tuple[str, int]] = []

    async def fake_pay(http, token, guild_id, uid, amount, balance, reason):
        if uid == "9":
            raise att.PayoutError("user not found")
        paid.append((uid, amount))

    monkeypatch.setattr(att, "add_to_unbelievaboat", fake_pay)

    def make_cog(**channels):
        cfg = parse_config(
            {"attendance": {"enabled": True, "amount": 10, "host_bonus": 5, **channels}}, require_token=False
        )
        guild = SimpleNamespace(id=99)
        bot = SimpleNamespace(
            features=SimpleNamespace(attendance=cfg.features.attendance, secret=lambda name: "token"),
            home_guild=guild,
            text_channel=lambda cid: rooms.get(cid) if cid else None,
        )
        cog = att.Attendance.__new__(att.Attendance)
        cog.bot, cog.http = bot, SimpleNamespace(closed=False)  # the fake payout never uses it
        return cog, guild

    s = {"name": "MMM: Brazil", "creator_id": "7", "awards": {}}
    cog, guild = make_cog(channel=1, recap_channel=2, payout_channel=3)

    async def go():
        await cog.pay(guild, s, {"7": 15, "8": 10, "9": 10})
        s["attendees"] = ["7", "8", "9"]
        await cog.post_recap(s)
        assert paid == [("7", 15), ("8", 10)]
        assert sent[1] == []  # check-in channel: nothing
        (recap,) = sent[2]
        assert "3 came" in recap.title and "Couldn't add Frumples for 1" in recap.footer.text
        (payout,) = sent[3]  # one message per payout run; the failed one isn't in it
        assert payout.description == "<@7> +15 · <@8> +10" and "MMM: Brazil" in payout.title
        assert "cash balance" in payout.footer.text

        await cog.pay(guild, s, {"7": 15, "8": 10})  # already paid: no money, no second message
        assert len(paid) == 2 and len(sent[3]) == 1

        # Taking someone off after the event takes their Frumples back, and says so.
        s.update(
            finalized=True,
            started_at=0.0,
            ended_at=3600.0,
            seconds={},
            open={},
            checked_in=[],
            added=["7", "8"],
            removed=[],
        )
        store.save(att.STATE, {"sessions": {"k": s}})
        assert await cog.change("k", "8", "remove") == "Removed and took back 10 Frumples."
        assert paid[-1] == ("8", -10)
        assert sent[3][-1].description == "<@8> -10" and sent[3][-1].title.startswith("↩️ Took back")

    asyncio.run(go())

    # Without a recap channel the recap goes to the check-in channel; without a payout channel, no payout message.
    for v in sent.values():
        v.clear()
    cog, guild = make_cog(channel=1)
    s2 = {"name": "FFF", "creator_id": None, "awards": {}, "attendees": ["8"]}

    async def go2():
        await cog.pay(guild, s2, {"8": 10})
        await cog.post_recap(s2)

    asyncio.run(go2())
    assert len(sent[1]) == 1 and sent[2] == [] and sent[3] == []


def test_a_quick_early_visit_doesnt_end_the_event(tmp_path, monkeypatch):
    """Like FFF on 2026-12-04: someone looked in for 26 seconds at the start and left; 15 minutes later the event
    ended with nobody counted, before anyone else arrived. Now only someone who stayed long enough starts that."""
    from types import SimpleNamespace

    import discord

    from pingwin import store

    s = {"started_at": 0.0, "seconds": {"1": 26}, "open": {}}
    assert not att.someone_counted(s, 30, 20 * 60)
    assert att.someone_counted({**s, "seconds": {"1": 26, "2": 700}}, 30, 20 * 60)  # half the time so far counts
    assert att.someone_counted({**s, "open": {"3": 0.0}}, 30, 20 * 60)  # still there

    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(att.time, "time", lambda: clock["t"])
    monkeypatch.setattr(att.discord.utils, "utcnow", lambda: datetime.fromtimestamp(clock["t"], tz=UTC))
    room = SimpleNamespace(voice_states={7: None})
    event = SimpleNamespace(
        id=1,
        name="FFF",
        description="",
        start_time=datetime.fromtimestamp(clock["t"], tz=UTC),
        end_time=None,
        status=discord.EventStatus.active,
        entity_type=discord.EntityType.voice,
        channel_id=10,
        creator_id=7,
    )
    guild = SimpleNamespace(id=99, scheduled_events=[event], get_channel={10: room}.get, get_member=lambda uid: None)
    cfg = parse_config({"attendance": {"enabled": True, "amount": 10}}, require_token=False)
    bot = SimpleNamespace(
        features=SimpleNamespace(attendance=cfg.features.attendance, secret=lambda name: ""),
        is_active=True,
        home_guild=guild,
        text_channel=lambda cid: None,
        loop=None,
        get_cog=lambda name: None,
    )

    async def go():
        cog = att.Attendance.__new__(att.Attendance)
        cog.bot, cog.http = bot, None

        async def tick(seconds, *here):
            clock["t"] += seconds
            room.voice_states = dict.fromkeys(here)
            await att.Attendance.check.coro(cog)
            return next(iter(store.load(att.STATE)["sessions"].values()))

        await tick(0, 7)  # in for a moment at the start
        await tick(26)  # gone
        s = await tick(20 * 60)  # 20 minutes of nobody: still open
        assert not s["finalized"]
        s = await tick(60, 7, 8)  # the others arrive
        s = await tick(40 * 60)  # and stay for the movie
        s = await tick(60)  # then everyone leaves
        assert not s["finalized"]
        s = await tick(16 * 60)  # 15 minutes after they've all gone: over
        assert s["finalized"] and s["attendees"] == ["7", "8"]

    asyncio.run(go())


def test_counting_people_in_another_voice_channel(tmp_path, monkeypatch):
    """Like MMM and FFF on 2026-12-07: the events list Streaming, but everyone watches in Beanbag Chairs."""
    from types import SimpleNamespace

    import discord

    from pingwin import store

    # One channel, as saved before it was a list, still reads.
    old = parse_config(
        {"attendance": {"rewards": [{"keywords": ["MMM"], "amount": 10, "voice": 11}]}}, require_token=False
    )
    assert old.features.attendance.rewards[0].voice == (11,) and att.voice_for("MMM", "", old.features.attendance) == [
        11
    ]
    raw = {"attendance": {"enabled": True, "rewards": [{"keywords": ["MMM", "FFF"], "amount": 10, "voice": [11, 13]}]}}
    cfg = parse_config(raw, require_token=False)
    a = cfg.features.attendance
    assert att.voice_for("MMM", "", a) == [11, 13] and att.voice_for("Game Day", "", a) == []
    assert cfg.features.as_json()["attendance"]["rewards"][0]["voice"] == ["11", "13"]
    empty = parse_config({"attendance": {"rewards": [{"keywords": ["MMM"], "amount": 10}]}}, require_token=False)
    assert att.voice_for("MMM", "", empty.features.attendance) == []  # just the event's own

    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(att.time, "time", lambda: clock["t"])
    monkeypatch.setattr(att.discord.utils, "utcnow", lambda: datetime.fromtimestamp(clock["t"], tz=UTC))
    # 2026-12-14: the event was started, and people moved to its own channel. Both count.
    streaming, beanbags = SimpleNamespace(voice_states={9: None}), SimpleNamespace(voice_states={7: None, 8: None})
    event = SimpleNamespace(
        id=1,
        name="MMM",
        description="",
        start_time=datetime.fromtimestamp(clock["t"], tz=UTC),
        end_time=None,
        status=discord.EventStatus.active,
        entity_type=discord.EntityType.voice,
        channel_id=10,
        creator_id=7,
    )
    gamers = SimpleNamespace(voice_states={5: None})  # 13: ticked too, someone watching from there
    guild = SimpleNamespace(
        id=99,
        scheduled_events=[event],
        get_channel={10: streaming, 11: beanbags, 13: gamers}.get,
        get_member=lambda uid: None,
    )
    bot = SimpleNamespace(
        features=SimpleNamespace(attendance=a, secret=lambda name: ""),
        is_active=True,
        home_guild=guild,
        text_channel=lambda cid: None,
        loop=None,
        get_cog=lambda name: None,
    )

    def move(uid, a, b):
        return (SimpleNamespace(id=uid, bot=False), SimpleNamespace(channel=a), SimpleNamespace(channel=b))

    async def go():
        cog = att.Attendance.__new__(att.Attendance)
        cog.bot, cog.http = bot, None
        await att.Attendance.check.coro(cog)
        (s,) = store.load(att.STATE)["sessions"].values()
        assert (s["channel_id"], s["also"]) == (10, [11, 13]) and att.rooms(s) == {10, 11, 13}
        assert sorted(s["open"]) == ["5", "7", "8", "9"]
        gamers.voice_states = {}
        await cog.on_voice_state_update(*move(5, SimpleNamespace(id=13), None))  # leaves straight away

        # 7 moves from Beanbag Chairs to the event's channel: still there, time keeps going.

        clock["t"] += 10 * 60
        await cog.on_voice_state_update(*move(7, SimpleNamespace(id=11), SimpleNamespace(id=10)))
        (s,) = store.load(att.STATE)["sessions"].values()
        assert "7" in s["open"] and "7" not in s["seconds"]
        # 8 goes to another voice channel altogether: that's leaving.
        await cog.on_voice_state_update(*move(8, SimpleNamespace(id=11), SimpleNamespace(id=12)))
        beanbags.voice_states, streaming.voice_states = {}, {7: None, 9: None}
        (s,) = store.load(att.STATE)["sessions"].values()
        assert "8" not in s["open"] and s["seconds"]["8"] == 600

        clock["t"] += 30 * 60
        event.status = discord.EventStatus.completed
        await att.Attendance.check.coro(cog)
        (s,) = store.load(att.STATE)["sessions"].values()
        assert s["finalized"] and s["attendees"] == ["7", "9"]  # 8 left after 10 minutes

    asyncio.run(go())


def test_two_changes_at_once_dont_pay_or_take_back_twice(tmp_path, monkeypatch):
    """Like 2026-12-07: the same take-back sent twice at the same moment took 10 Frumples back twice."""
    from types import SimpleNamespace

    from pingwin import store

    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    moved: list[tuple[str, int]] = []

    async def slow_pay(http, token, guild_id, uid, amount, balance, reason):
        await asyncio.sleep(0.01)  # UnbelievaBoat takes a moment: the other request gets in meanwhile
        moved.append((uid, amount))

    monkeypatch.setattr(att, "add_to_unbelievaboat", slow_pay)
    cfg = parse_config({"attendance": {"enabled": True, "amount": 10}}, require_token=False)
    bot = SimpleNamespace(
        features=SimpleNamespace(attendance=cfg.features.attendance, secret=lambda name: "token"),
        home_guild=SimpleNamespace(id=99),
        text_channel=lambda cid: None,
    )
    s = {
        "name": "MMM",
        "creator_id": None,
        "amount": 10,
        "finalized": True,
        "started_at": 0.0,
        "ended_at": 3600.0,
        "seconds": {},
        "open": {},
        "checked_in": [],
        "added": [],
        "removed": [],
        "attendees": [],
        "awards": {},
    }
    store.save(att.STATE, {"sessions": {"k": s}})

    async def go():
        cog = att.Attendance.__new__(att.Attendance)
        cog.bot, cog.http = bot, SimpleNamespace(closed=False)
        await asyncio.gather(cog.change("k", "8", "add"), cog.change("k", "8", "add"))
        assert moved == [("8", 10)]
        await asyncio.gather(cog.change("k", "8", "remove"), cog.change("k", "8", "remove"))
        assert moved == [("8", 10), ("8", -10)]

    asyncio.run(go())


def test_an_in_person_event_with_voice_channels_ticked():
    from types import SimpleNamespace

    import discord

    event = SimpleNamespace(
        id=1,
        name="Game Day",
        entity_type=discord.EntityType.external,
        channel_id=None,
        creator_id=7,
        start_time=datetime.fromtimestamp(0, tz=UTC),
    )
    cog = att.Attendance.__new__(att.Attendance)
    cfg = parse_config({"attendance": {"enabled": True}}, require_token=False)
    cog.bot = SimpleNamespace(features=SimpleNamespace(attendance=cfg.features.attendance))
    s = cog._new_session(event, 0.0, None, [11, 13, 11])
    assert (s["kind"], s["channel_id"], s["also"]) == ("voice", 11, [13]) and att.rooms(s) == {11, 13}
    s = cog._new_session(event, 0.0, None, [])
    assert (s["kind"], s["channel_id"], att.rooms(s)) == ("external", None, set())


def test_a_mod_approves_each_payout(tmp_path, monkeypatch):
    """2026-12-18: a mod paid by hand at 11:51 PM and Pingwin paid the same six at 12:22 AM. With approval on,
    Pingwin posts who it counted, pings the host, and pays only when a mod presses Pay (or never, on Skip)."""
    from types import SimpleNamespace

    import discord

    from pingwin import store

    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    paid: list[tuple[str, int]] = []

    async def fake_pay(http, token, guild_id, uid, amount, balance, reason):
        paid.append((uid, amount))

    monkeypatch.setattr(att, "add_to_unbelievaboat", fake_pay)
    posts: dict[int, list] = {2: [], 3: []}
    cards: dict[int, dict] = {}

    class Room(discord.TextChannel):
        def __init__(self, cid):
            self.cid = cid
            self.id = cid

        async def send(self, content=None, **kw):
            mid = 500 + len(cards)
            cards[mid] = {"content": content, **kw}
            posts[self.cid].append(mid)
            return SimpleNamespace(id=mid)

        def get_partial_message(self, mid):
            async def edit(**kw):
                cards[mid].update(kw)

            return SimpleNamespace(edit=edit)

    rooms = {2: Room(2), 3: Room(3)}
    cfg = parse_config(
        {"attendance": {"enabled": True, "amount": 10, "recap_channel": 2, "payout_channel": 3, "approve": True}},
        require_token=False,
    )
    bot = SimpleNamespace(
        features=SimpleNamespace(attendance=cfg.features.attendance, secret=lambda name: "token"),
        home_guild=SimpleNamespace(id=99),
        text_channel=lambda cid: rooms.get(cid),
        is_mod=lambda user: getattr(user, "mod", False),
    )

    def session(name):
        return {
            "name": name,
            "creator_id": "7",
            "amount": 10,
            "finalized": False,
            "started_at": 0.0,
            "seconds": {"7": 3600, "8": 3600},
            "open": {},
            "checked_in": [],
            "added": [],
            "removed": [],
            "awards": {},
        }

    async def go():
        cog = att.Attendance.__new__(att.Attendance)
        cog.bot, cog.http = bot, SimpleNamespace(closed=False)
        state = {"sessions": {"1-1": session("FFF"), "2-2": session("MMM")}}
        for key in ("1-1", "2-2"):
            await cog.finalize(bot.home_guild, key, state["sessions"][key], 3600.0)
        store.save(att.STATE, state)
        assert paid == []  # nothing paid yet
        s = state["sessions"]["1-1"]
        assert {u: w["status"] for u, w in s["awards"].items()} == {"7": "waiting", "8": "waiting"}
        card = cards[s["approval"]["card"][1]]
        assert card["content"].startswith("<@7> Pingwin is about to pay Frumples for **FFF**")
        assert [u.id for u in card["allowed_mentions"].users] == [7]  # only the host is pinged
        assert [b.item.label for b in card["view"].children] == ["Pay them", "Skip (paid by hand)"]
        assert card["embed"].description == "<@7> +10 · <@8> +10"

        # Someone added while it waits: counted, not paid, and the card shows them.
        assert "once a mod presses Pay" in await cog.change("1-1", "9", "add")
        assert paid == [] and "<@9> +10" in cards[s["approval"]["card"][1]]["embed"].description

        # A mod presses Pay: everyone counted is paid once, and the card says who approved it.
        assert await cog.decide("1-1", "pay", "Mod A") == "Paid 3."
        assert sorted(paid) == [("7", 10), ("8", 10), ("9", 10)]
        card = cards[store.load(att.STATE)["sessions"]["1-1"]["approval"]["card"][1]]
        assert (
            card["view"] is None and "paid" in card["embed"].title and "Approved by Mod A" in card["embed"].footer.text
        )
        assert len(posts[3]) == 1  # one payout note in #frumple-management
        assert await cog.decide("1-1", "pay", "Mod B") == "Already paid by Mod A."
        assert len(paid) == 3

        # The other event was paid by hand: Skip. Nothing is paid then, or later.
        assert (await cog.decide("2-2", "skip", "Mod A")).startswith("Skipped")
        assert "skipped this event's payout" in await cog.change("2-2", "9", "add")
        s2 = store.load(att.STATE)["sessions"]["2-2"]
        assert len(paid) == 3 and {w["status"] for w in s2["awards"].values()} == {"skipped"}
        assert "not paid by Pingwin" in cards[s2["approval"]["card"][1]]["embed"].title

        # The dashboard's Pay is the same as the card's.
        state = store.load(att.STATE)
        state["sessions"]["3-3"] = session("Book club")
        await cog.finalize(bot.home_guild, "3-3", state["sessions"]["3-3"], 3600.0)
        store.save(att.STATE, state)
        assert await cog.change("3-3", "", "pay") == "Paid 2."

        # Only mods and the host can press the buttons.
        button = att.PayoutButton("1-1", "pay")
        said = []

        async def send(msg, **kw):
            said.append(msg)

        stranger = SimpleNamespace(
            user=SimpleNamespace(id=5, mod=False, display_name="X", name="x"),
            client=SimpleNamespace(get_cog=lambda n: cog, is_mod=bot.is_mod),
            response=SimpleNamespace(send_message=send),
        )
        await button.callback(stranger)
        assert said == ["That's for mods and the event's host."]

    asyncio.run(go())


def test_a_laptop_with_old_lists_pays_nobody(monkeypatch):
    """It took over while asleep during the outage: someone may have been paid that it doesn't know about."""
    from types import SimpleNamespace

    award = {"amount": 10, "status": "waiting"}
    state = {"sessions": {"1-2": {"name": "Movie", "finalized": True, "awards": {"5": award}}}}
    monkeypatch.setattr(att.store, "load", lambda _: state)
    monkeypatch.setattr(att.store, "save", lambda *_: pytest.fail("saved"))
    cog = att.Attendance.__new__(att.Attendance)
    cog.bot = SimpleNamespace(files_old=True, home_guild=SimpleNamespace(id=1))
    for op in ("pay", "skip"):
        assert asyncio.run(cog._decide("1-2", op, "a mod")) == att.OLD_FILES
    assert asyncio.run(cog._change("1-2", "5", "pay")) == att.OLD_FILES
    assert award["status"] == "waiting"
