"""Movies held over: "Skipped till next week" on a night's card keeps its movie for the next showing.

A series' held movie is saved with its movie night state as {"title", "year", "imdb_id", "after", "at", "status"}.
It's for the first showing after `after` that isn't in a break, so a break added later moves it along. `status`:
"waiting" until that showing starts, then "asked" (its "did it happen?" card is up); "replaced" (a mod set another
movie for that night) or "dropped" (a mod let it go, or it was watched some other time)."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

import discord

from ... import breaks, store

if TYPE_CHECKING:
    pass
from .common import (
    DEFAULT_RUNTIME,
    PINGWIN_POLLS,
    STATE,
    _day_label,
    _same_title,
    _yr,
    is_franchise,
    log,
)


class HeldMixin:
    """Part of the movie night cog (MovieNight, in cog.py)."""

    def held_movie(self, s, *statuses: str) -> tuple[dict[str, Any], datetime] | None:
        """The movie held over for this series and the showing it's for, if its status is one of `statuses`
        (none given: "waiting", so until that showing starts)."""
        h = self._data(store.load(STATE), s).get("held")
        if not h or h.get("status") not in (statuses or ("waiting",)):
            return None
        night = self.next_showing(s, datetime.fromisoformat(h["after"]))
        return (h, night) if night is not None else None

    def _poll_skips(self, s) -> list[dict[str, Any]]:
        """The showings a poll can't pick a movie for: breaks, and the night that already has its movie."""
        skips = self.series_breaks(s)
        held = self.held_movie(s, "waiting", "asked", "replaced")
        if held is not None:
            day = held[1].date().isoformat()
            skips = [*skips, {"from": day, "until": day}]
        return skips

    def can_hold(self, req: dict[str, Any]) -> bool:
        """Does this night's card get "Skipped till next week"? It needs a movie and a next showing. A franchise
        queue doesn't: a skipped part stays next in line anyway."""
        s = self.series(req.get("series") or "")
        return bool(
            s is not None
            and req.get("kind") == "detected"
            and (req.get("data") or {}).get("expected")
            and getattr(s, "showtime", "")
            and not is_franchise(s)
        )

    async def hold_movie(self, s, movie: dict[str, Any], day: str) -> str:
        """Keep `movie` for the first showing after the skipped night `day`. A poll that's running for that
        showing stays open until the one after, with its votes. Returns what happens, for the mods."""
        now = datetime.now(self.bot.features.tz)
        after = max(now, datetime.combine(date.fromisoformat(day) + timedelta(days=1), datetime.min.time(), now.tzinfo))
        night = self.next_showing(s, after)
        if night is None:
            return ""
        state = store.load(STATE)
        data = self._data(state, s)
        data["held"] = {
            **{k: movie[k] for k in ("title", "year", "imdb_id") if movie.get(k)},
            "after": after.isoformat(),
            "at": time.time(),
            "status": "waiting",
        }
        store.save(STATE, state)
        later = breaks.next_showing(s.showtime, night, self._poll_skips(s))
        moved = []
        for p in data["polls"]:
            if later is None or p.get("status") != "open" or p.get("kind") not in PINGWIN_POLLS:
                continue
            if discord.utils.parse_time(p["ends"]) <= night:
                p["ends_before_hold"] = p["ends"]
                p["ends"] = later.astimezone(discord.utils.utcnow().tzinfo).isoformat()
                moved.append(p)
        if moved:
            store.save(STATE, state)
        log.info("%s: %s is held over for %s", s.name, movie["title"], night.date().isoformat())
        msg = f"**{movie['title']}**{_yr(movie)} is up on {_day_label(night.date().isoformat())} instead."
        if moved:
            await self._show_new_close(s, moved)
            msg += f" The poll that's running stays open until {_day_label(later.date().isoformat())}, votes included."
        elif getattr(s, "auto_poll", False):
            msg += " The next poll waits until after that."
        return msg

    async def release_held(self, s, by: str = "") -> str:
        """A mod lets the held movie go: the next poll no longer waits for it, and a poll that was kept open
        longer closes when it was going to."""
        state = store.load(STATE)
        data = self._data(state, s)
        h = data.get("held")
        if not h or h.get("status") != "waiting":
            return f"No movie is held over for {s.name}."
        h["status"] = "dropped"
        back = []
        for p in data["polls"]:
            was = p.pop("ends_before_hold", None)
            if was and p.get("status") == "open" and discord.utils.parse_time(was) > discord.utils.utcnow():
                p["ends"] = was
                back.append(p)
        store.save(STATE, state)
        await self._show_new_close(s, back)
        log.info("%s: %s isn't held over anymore, by %s", s.name, h["title"], by)
        return f"**{h['title']}** isn't held over for {s.name} anymore. It's still on the watchlist if it was there."

    def _held_settled(self, s, title: str, year: Any = None, night: str | None = None) -> None:
        """The held movie isn't waiting anymore: `title` is being asked about for `night`, or (without one) was
        watched."""
        held = self.held_movie(s)
        if held is None:
            return
        same = _same_title(held[0], title, year)
        if held[1].date().isoformat() != night if night else not same:
            return
        state = store.load(STATE)
        self._data(state, s)["held"]["status"] = "dropped" if not night else "asked" if same else "replaced"
        store.save(STATE, state)

    async def _show_new_close(self, s, polls: list[dict[str, Any]]) -> None:
        """Put a poll's new closing time on its message (an edit, so nobody is pinged)."""
        for p in polls:
            channel = self.bot.get_channel(p["channel_id"])
            if not isinstance(channel, discord.TextChannel):
                continue
            try:
                await channel.get_partial_message(p["message_id"]).edit(
                    content=await self._poll_note(s, p, channel.guild), allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as e:
                log.warning("Couldn't show the %s poll's new closing time: %s", s.name, e)

    async def run_held(self) -> None:
        """When a held movie's showing starts, ask the movie mods whether it happened, like after a poll."""
        now = datetime.now(self.bot.features.tz)
        for s in self.all_series:
            held = self.held_movie(s)
            if held is None or now < held[1]:
                continue
            h, night = held
            state = store.load(STATE)
            self._data(state, s)["held"]["status"] = "asked"  # saved before posting, so a slow post isn't repeated
            store.save(STATE, state)
            m = await self._card_movie(h["title"], h.get("year"), h.get("imdb_id"))
            runtime = (m or {}).get("runtime") or DEFAULT_RUNTIME
            await self.ask_night(
                s,
                night.date().isoformat(),
                {k: h[k] for k in ("title", "year", "imdb_id") if h.get(k)},
                "Held over from a skipped week",
                night.timestamp() + (runtime + 10) * 60,
            )
