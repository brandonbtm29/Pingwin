"""Watchlist additions: one post per watchlist per day that grows, instead of a message per movie; old posts removed
after a few days. (2026-12-07: twenty-one movies added one evening meant twenty-one messages in #events.)"""

import asyncio
import time
from types import SimpleNamespace as NS

import discord
from test_movie_fixes import Chan, data, make_cog, mmm  # noqa: F401  (data is an autouse fixture)

from pingwin import store
from pingwin.cogs import movienight
from pingwin.cogs.movienight.notices import EXPIRING, NOTICES, added_text


class Room(Chan):
    """A channel whose messages can be edited and deleted."""

    def __init__(self):
        super().__init__(1)
        self.texts: dict[int, str] = {}
        self.deleted: list[int] = []
        self.gone: set[int] = set()  # deleted by someone else
        self.refuse: dict[int, Exception] = {}

    async def send(self, *a, **kw):
        msg = await super().send(*a, **kw)
        self.texts[msg.id] = a[0] if a else kw.get("content")
        return msg

    def get_partial_message(self, mid):
        room = self

        async def edit(content=None, **kw):
            if mid in room.gone:
                raise discord.NotFound(NS(status=404, reason="Not Found"), "Unknown Message")
            room.texts[mid] = content

        async def delete():
            if mid in room.refuse:
                raise room.refuse[mid]
            if mid in room.gone:
                raise discord.NotFound(NS(status=404, reason="Not Found"), "Unknown Message")
            room.deleted.append(mid)

        return NS(id=mid, edit=edit, delete=delete)


def setup(**cfg):
    cog, _ = make_cog([mmm()], **cfg)
    room = Room()
    cog.bot.text_channel = lambda cid: room if cid else None
    cog.bot.persona = NS(say=lambda key, **v: f"🎬 **{v['title']}** joined the {v['series']} watchlist ({v['by']}).")
    store.save(movienight.STATE, {"mmm": {"nominations": [], "polls": []}})
    return cog, room


def test_the_post_text():
    assert added_text("MMM", [["Heat", 7]], lambda key, **v: f"{v['title']} by {v['by']}") == "Heat by <@7>"
    text = added_text("MMM", [["Heat", 7], ["Ronin", 8], ["Thief", 7], ["Brazil", 0]])
    assert text == (
        "🎬 New on the MMM watchlist today:\n• <@7>: **Heat**, **Thief**\n• <@8>: **Ronin**\n• A mod: **Brazil**"
    )


def test_a_days_additions_share_one_post():
    async def go():
        cog, room = setup()
        for title, by in (("Heat", 7), ("Ronin", 8), ("Thief", 7)):
            assert "Added" in await cog.apply("nominate", "MMM", {"title": title}, by)
        assert len(room.sent) == 1  # one new message (one notification); the rest were edits
        (mid,) = room.texts
        assert room.texts[mid] == "🎬 New on the MMM watchlist today:\n• <@7>: **Heat**, **Thief**\n• <@8>: **Ronin**"
        state = store.load(movienight.STATE)
        assert state[NOTICES]["mmm"]["message"] == mid and len(state[NOTICES]["mmm"]["added"]) == 3
        ((_, m, at),) = state[EXPIRING]
        assert m == mid and 6.9 * 86400 < at - time.time() <= 7 * 86400  # removed in a week

        # A new day starts a new post.
        state[NOTICES]["mmm"]["day"] = "2026-01-01"
        store.save(movienight.STATE, state)
        await cog.apply("nominate", "MMM", {"title": "Collateral"}, 7)
        assert (
            len(room.sent) == 2 and room.texts[max(room.texts)] == "🎬 **Collateral** joined the MMM watchlist (<@7>)."
        )

        # Someone deleted today's post: the next addition starts another.
        room.gone.add(max(room.texts))
        await cog.apply("nominate", "MMM", {"title": "Miami Vice"}, 8)
        assert len(room.sent) == 3

    asyncio.run(go())


def test_a_long_day_starts_a_second_post_and_quick_additions_dont_race():
    async def go():
        cog, room = setup()
        room.delay = 0.001  # Discord takes a moment, so these overlap
        titles = [f"A Movie With Quite A Long Title Number {i}" for i in range(60)]
        await asyncio.gather(*(cog.apply("nominate", "MMM", {"title": t}, 7) for t in titles))
        assert 2 <= len(room.sent) <= 3 and all(len(t) <= 2000 for t in room.texts.values())
        shown = "".join(room.texts.values())
        assert all(f"**{t}**" in shown for t in titles)  # none lost while they overlapped

    asyncio.run(go())


def test_a_post_per_movie_or_none():
    async def go():
        cog, room = setup(watchlist_posts="each", watchlist_posts_days=0)
        await cog.apply("nominate", "MMM", {"title": "Heat"}, 7)
        await cog.apply("nominate", "MMM", {"title": "Ronin"}, 7)
        assert len(room.sent) == 2 and EXPIRING not in store.load(movienight.STATE)  # 0 days = keep them
        cog, room = setup(watchlist_posts="off")
        assert "Added" in await cog.apply("nominate", "MMM", {"title": "Heat"}, 7)
        assert room.sent == []

    asyncio.run(go())


def test_old_posts_are_removed():
    async def go():
        cog, room = setup()
        now = time.time()
        state = store.load(movienight.STATE)
        state[EXPIRING] = [[1, 101, now - 5], [1, 102, now - 5], [1, 103, now - 5], [1, 104, now + 3600]]
        state[NOTICES] = {"mmm": {"channel": 1, "message": 101, "day": "2026-12-07", "added": [["Heat", 7]]}}
        store.save(movienight.STATE, state)
        room.gone.add(102)  # already deleted by hand
        room.refuse[103] = discord.HTTPException(NS(status=503, reason="Unavailable"), "try later")
        await cog.expire_notices()
        assert room.deleted == [101]
        state = store.load(movienight.STATE)
        assert [x[1] for x in state[EXPIRING]] == [103, 104]  # 103 is tried again next time; 104 isn't due
        assert NOTICES not in state or "mmm" not in state[NOTICES]  # the next addition starts a new post

    asyncio.run(go())
