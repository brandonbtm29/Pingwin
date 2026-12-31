""" "Skipped till next week" on a night's card: the movie is kept for the next showing, and polls wait for it."""

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

import discord
import pytest
from discord.ext import tasks
from test_movie_fixes import ET, confirm, fff, history, make_cog, mmm, night_request, nom, use_clock

from pingwin import movies, store, syncmerge
from pingwin.cogs import movienight
from pingwin.cogs.movienight.views import RequestButton

NOV2, NOV9, NOV16 = (datetime(2026, 11, d, 20, 30, tzinfo=ET) for d in (2, 9, 16))


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    monkeypatch.setattr(tasks.Loop, "start", lambda self, *a, **kw: None)  # cogs are made outside the event loop
    return tmp_path


def setup(monkeypatch, polls=(), **state):
    """MMM with automatic polls, on Monday Nov 2 at 10:30 PM; the poll picked Arrival. Returns what gets polled."""
    clock = use_clock(monkeypatch, datetime(2026, 11, 2, 22, 30, tzinfo=ET))
    s = NS(**vars(mmm()), auto_poll=True)
    cfg = {"auto_poll_minutes": 90, "auto_pick": "random", "poll_options": 3, "poll_hours": 24, "pick_mix": ()}
    cog, ch = make_cog([s], **cfg)
    noms = [nom("a", "Arrival", 2016), nom("b", "Big"), nom("c", "Contact")]
    store.save(
        movienight.STATE, {"mmm": {"nominations": noms, "polls": list(polls), "auto_poll": "2026-10-26", **state}}
    )
    posted = []

    async def post_poll(s, picks, hours, question, closes=None, *a, **kw):
        posted.append(closes)
        return NS(), ""

    cog.post_poll = post_poll
    return clock, cog, ch, s, posted


def poll(ends: datetime, **kw):
    return {
        "kind": "plurality",
        "pid": "ab12",
        "message_id": 7,
        "channel_id": 1,
        "options": ["b", "c"],
        "labels": {"b": "Big", "c": "Contact"},
        "ballots": {"5": ["b"]},
        "ends": ends.isoformat(),
        "created": "2026-11-01T00:00:00+00:00",
        "status": "open",
        **kw,
    }


def mmm_state():
    return store.load(movienight.STATE)["mmm"]


async def skip_till_next_week(cog, s, day="2026-11-02"):
    await cog.ask_night(s, day, {"title": "Arrival", "year": 2016}, "The poll picked", 0)
    return await confirm(cog, "MMM", day, approve=False, later=True)


def cards(ch):
    return [t for t in ch.sent if isinstance(t, dict)]


def labels(card):
    return [getattr(c.item, "label", "") for c in card["view"].children]


def test_the_movie_is_kept_and_the_next_poll_waits(monkeypatch):
    clock, cog, ch, s, posted = setup(monkeypatch)

    async def go():
        msg = await skip_till_next_week(cog, s)
        assert labels(cards(ch)[0])[-2:] == ["We skipped it", "Skipped till next week"]
        assert "**Arrival** (2016) is up on Mon, Nov 9 instead. The next poll waits" in msg
        assert history() == [] and not mmm_state()["nominations"][0]["watched"]
        for now in (clock["now"], NOV9 - timedelta(hours=1)):
            clock["now"] = now
            await cog.run_held()
            await cog.run_auto_polls()
        assert posted == [] and len(cards(ch)) == 1
        info = await cog.reminder_info("MMM", NOV9)
        assert info["line"] == "🍿 Tonight: **Arrival** (2016), held over from a skipped week."
        clock["now"] = NOV9 + timedelta(minutes=1)
        await cog.run_held()
        await cog.run_held()
        assert len(cards(ch)) == 2 and "Yes, we watched Arrival" in labels(cards(ch)[1])
        clock["now"] = NOV9 + timedelta(minutes=95)
        await cog.run_auto_polls()
        assert posted == []  # that night's card is still waiting
        await confirm(cog, "MMM", "2026-11-09")
        await cog.run_auto_polls()
        await cog.run_auto_polls()
        assert history() == [("Arrival", "2026-11-09")] and posted == [NOV16]

    asyncio.run(go())


def test_it_can_be_skipped_again_and_a_break_moves_it_along(monkeypatch):
    clock, cog, ch, s, posted = setup(monkeypatch)

    async def go():
        await skip_till_next_week(cog, s)
        clock["now"] = NOV9 + timedelta(hours=2)
        await cog.run_held()
        msg = await confirm(cog, "MMM", "2026-11-09", approve=False, later=True)
        assert "Mon, Nov 16" in msg
        cog.add_break(s, 1, date(2026, 11, 16))
        assert cog.held_movie(s)[1].date() == date(2026, 11, 23)
        clock["now"] = NOV16 + timedelta(hours=2)
        await cog.run_held()
        await cog.run_auto_polls()
        assert posted == [] and len(cards(ch)) == 2  # nothing on the week off

    asyncio.run(go())


def test_a_card_answered_late_keeps_the_movie_for_the_next_showing_to_come(monkeypatch):
    clock, cog, _, s, _ = setup(monkeypatch)

    async def go():
        await cog.ask_night(s, "2026-11-02", {"title": "Arrival"}, "The poll picked", 0)
        clock["now"] = NOV9 + timedelta(days=1)
        assert "Mon, Nov 16" in await confirm(cog, "MMM", "2026-11-02", approve=False, later=True)

    asyncio.run(go())


def test_a_running_poll_stays_open_a_week_longer_with_its_votes(monkeypatch):
    clock, cog, ch, s, posted = setup(monkeypatch, polls=[poll(NOV9)])
    edits = []

    class Text(discord.TextChannel):
        def __init__(self):
            self.id, self.guild = 1, NS()

        def get_partial_message(self, mid):
            async def edit(**kw):
                edits.append((mid, kw))

            return NS(edit=edit)

    cog.bot.get_channel = lambda cid: Text()

    async def go():
        msg = await skip_till_next_week(cog, s)
        assert "stays open until Mon, Nov 16, votes included" in msg
        (p,) = mmm_state()["polls"]
        assert datetime.fromisoformat(p["ends"]) == NOV16 and p["ballots"] == {"5": ["b"]} and p["status"] == "open"
        (edit,) = [kw for mid, kw in edits if mid == 7]
        assert f"<t:{int(NOV16.timestamp())}:F>" in edit["content"]
        assert not edit["allowed_mentions"].roles
        clock["now"] = NOV9 + timedelta(hours=2)
        await cog.run_held()
        assert night_request("MMM", "2026-11-09")["data"]["expected"]["title"] == "Arrival"
        assert cog._poll_showing(s, p["ends"]) == NOV16  # its winner is for the week after
        await confirm(cog, "MMM", "2026-11-09")
        await cog.run_auto_polls()
        assert posted == []  # that poll is still running

    asyncio.run(go())


def test_polls_started_meanwhile_are_for_the_showing_after(monkeypatch):
    _, cog, _, s, _ = setup(monkeypatch)

    async def go():
        assert cog.poll_timing(s, None)[0] == NOV9
        await skip_till_next_week(cog, s)
        assert cog.poll_timing(s, None)[0] == NOV16
        assert cog._poll_showing(s, (NOV9 - timedelta(days=3)).isoformat()) == NOV16  # one with its own length

    asyncio.run(go())


def test_letting_the_movie_go_brings_the_poll_back(monkeypatch):
    clock, cog, _, s, posted = setup(monkeypatch)

    async def go():
        await skip_till_next_week(cog, s)
        await cog.run_auto_polls()
        assert posted == []
        assert "isn't held over" in await cog.release_held(s, "Mod")
        assert cog.held_movie(s) is None and "No movie is held over" in await cog.release_held(s, "Mod")
        await cog.run_auto_polls()
        assert posted == [NOV9]
        clock["now"] = NOV9 + timedelta(minutes=1)
        await cog.run_held()
        assert movies.load()["pending"] and all(r["status"] != "pending" for r in movies.load()["pending"].values())

    asyncio.run(go())


def test_letting_the_movie_go_closes_the_kept_poll_when_it_was_going_to(monkeypatch):
    soon = discord.utils.utcnow() + timedelta(days=3)
    kept = poll(soon + timedelta(days=7), ends_before_hold=soon.isoformat())
    held = {"title": "Arrival", "after": NOV2.isoformat(), "at": 1.0, "status": "waiting"}
    _, cog, _, s, _ = setup(monkeypatch, polls=[kept], held=held)
    asyncio.run(cog.release_held(s, "Mod"))
    (p,) = mmm_state()["polls"]
    assert p["ends"] == soon.isoformat() and "ends_before_hold" not in p


def test_watching_it_sooner_or_picking_another_movie_settles_it(monkeypatch):
    clock, cog, ch, s, _ = setup(monkeypatch)

    async def go():
        await skip_till_next_week(cog, s)
        clock["now"] = datetime(2026, 11, 5, 22, 0, tzinfo=ET)
        night = {"title": "Arrival", "year": 2016, "imdb_id": None, "date": "2026-11-05", "rate": False}
        await cog.apply("night", "MMM", night, 1)
        assert cog.held_movie(s) is None

        await cog.hold_movie(s, {"title": "Big"}, "2026-11-02")
        await cog.apply("tonight", "MMM", {"title": "Contact", "when": NOV9.isoformat()}, 1)
        cog._read_polls = lambda *a, **kw: asyncio.sleep(0, [])
        assert await cog.reminder_info("MMM", NOV9) is None  # not "Tonight: Big"
        assert cog.poll_timing(s, None)[0] == NOV16  # that night still has its movie
        clock["now"] = NOV9 + timedelta(minutes=1)
        await cog.run_held()
        assert night_request("MMM", "2026-11-09")["data"]["expected"]["title"] == "Contact"

    asyncio.run(go())


def test_no_button_without_a_movie_a_showtime_or_for_a_franchise(monkeypatch):
    use_clock(monkeypatch, datetime(2026, 11, 6, 22, 30, tzinfo=ET))
    cog, _ = make_cog([mmm(), fff(), NS(**{**vars(mmm("")), "name": "Extra"})])

    def can(series, **d):
        return cog.can_hold({"kind": "detected", "series": series, "data": d})

    movie = {"title": "Aliens"}
    assert can("MMM", expected=movie) and not can("MMM", voice={"people": 4})
    assert not can("FFF", expected=movie) and not can("Extra", expected=movie)

    async def go():
        await cog.ask_night(cog.series("FFF"), "2026-11-06", movie, "Part 2", 0)
        msg = await confirm(cog, "FFF", "2026-11-06", approve=False, later=True)  # say, an old movie page
        assert not msg.ok and night_request("FFF", "2026-11-06")  # still waiting

    asyncio.run(go())


def test_the_button_only_works_for_movie_mods_and_answers_first():
    assert RequestButton.__discord_ui_compiled_template__.fullmatch("pingwin:mvq:ab12:later")["act"] == "later"
    calls = []

    async def decide(rid, approve, who, **kw):
        calls.append(("decide", rid, approve, kw))
        return "done"

    def click(mod):
        async def defer():
            calls.append("defer")

        async def send_message(text, **kw):
            calls.append(text)

        async def edit(**kw):
            calls.append(kw["content"])

        cog = NS(is_movie_mod=lambda u: mod, decide=decide)
        return NS(
            client=NS(get_cog=lambda n: cog),
            user=NS(),
            response=NS(defer=defer, send_message=send_message),
            message=NS(edit=edit),
        )

    async def go():
        await RequestButton("ab12", "later").callback(click(False))
        assert calls == ["Only movie mods can approve these."]
        calls.clear()
        await RequestButton("ab12", "later").callback(click(True))
        assert calls == ["defer", ("decide", "ab12", False, {"later": True}), "done"]

    asyncio.run(go())


def test_two_pcs_copies_keep_the_later_hold():
    def state(**held):
        return {"mmm": {"nominations": [], "polls": [], **({"held": held} if held else {})}}

    old, new = {"title": "Big", "at": 1.0, "status": "asked"}, {"title": "Arrival", "at": 2.0, "status": "waiting"}
    for cur, other, want in (
        (state(**old), state(**new), new),
        (state(**new), state(**old), new),
        (state(), state(**new), new),
        (state(**new), state(**{**new, "status": "asked"}), {**new, "status": "asked"}),
    ):
        out, m = syncmerge.merge_movienight(cur, other)
        assert out["mmm"]["held"] == want and not m.unsure
