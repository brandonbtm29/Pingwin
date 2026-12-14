"""Watchlist announcements: one post per watchlist per day that grows as movies are added, and old posts tidied away.

Posting a new message for every movie added sends a notification (and an unread line) each time; adding twenty
movies in an evening meant twenty messages. Editing one message doesn't notify anyone, so a day's additions to a
watchlist share one post. Posts can also be removed after a few days: the watchlist itself is always on the movie
pages and in /pingwin movie list.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any

import discord

from ... import store
from ...features import slug
from .common import STATE, log, series_label

NOTICES = "notices"  # in the movie night state: {"<series slug>": {channel, message, day, added: [[title, by]]}}
EXPIRING = "notices_expire"  # [[channel id, message id, delete at]]
LIMIT = 1900  # a message holds 2000 characters; a bigger day starts a second post


def added_text(series: str, added: list[list[Any]], say=None) -> str:
    """The post for a day's additions to one watchlist: who added what, in the order they came in."""
    if len(added) == 1 and say is not None:
        title, by = added[0]
        return say("movie_nominated", title=title, series=series, by=f"<@{by}>" if by else "a mod")
    order: list[Any] = []
    titles: dict[Any, list[str]] = {}
    for title, by in added:
        if by not in titles:
            order.append(by)
            titles[by] = []
        titles[by].append(f"**{title}**")
    lines = [f"🎬 New on the {series} watchlist today:"]
    for by in order:
        who = f"<@{by}>" if by else "A mod"
        lines.append(f"• {who}: {', '.join(titles[by])}")
    return "\n".join(lines)


class NoticesMixin:
    """Part of the movie night cog (MovieNight, in cog.py)."""

    def _notice_lock(self) -> asyncio.Lock:
        return self.__dict__.setdefault("_notices", asyncio.Lock())

    async def announce_added(self, s, title: str, by: int) -> None:
        """Say a movie was added to series `s`'s watchlist, as *Watchlist additions* says."""
        mode = getattr(self.cfg, "watchlist_posts", "daily")
        if mode == "off":
            return
        channel = self.announce_channel(s)
        if channel is None:
            return
        say = self.bot.persona.say
        if mode == "each":
            try:
                msg = await channel.send(
                    say("movie_nominated", title=title, series=series_label(s), by=f"<@{by}>" if by else "a mod"),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException as e:
                log.warning("Couldn't announce %s on the %s watchlist: %s", title, s.name, e)
                return
            self._expire_later(channel.id, msg.id)
            return
        async with self._notice_lock():  # one at a time, so two quick additions don't each start a post
            day = datetime.now(self.bot.features.tz).date().isoformat()
            state = store.load(STATE)
            post = state.get(NOTICES, {}).get(slug(s.name))
            if post and post.get("day") == day and post.get("channel") == channel.id:
                added = [*post.get("added", []), [title, by or 0]]
                text = added_text(series_label(s), added, say)
                if len(text) <= LIMIT:
                    try:
                        msg = channel.get_partial_message(post["message"])
                        await msg.edit(content=text, allowed_mentions=discord.AllowedMentions.none())
                        self._save_notice(s, {**post, "added": added})
                        return
                    except discord.NotFound:
                        pass  # someone deleted it: start a new one
                    except discord.HTTPException as e:
                        log.warning("Couldn't update the %s watchlist post: %s", s.name, e)
                        return
            added = [[title, by or 0]]
            try:
                msg = await channel.send(
                    added_text(series_label(s), added, say), allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as e:
                log.warning("Couldn't announce %s on the %s watchlist: %s", title, s.name, e)
                return
            self._save_notice(s, {"channel": channel.id, "message": msg.id, "day": day, "added": added})
            self._expire_later(channel.id, msg.id)

    def _save_notice(self, s, post: dict[str, Any]) -> None:
        state = store.load(STATE)  # re-loaded: nothing to wait on between this and the save
        state.setdefault(NOTICES, {})[slug(s.name)] = post
        store.save(STATE, state)

    def _expire_later(self, channel_id: int, message_id: int) -> None:
        days = float(getattr(self.cfg, "watchlist_posts_days", 7) or 0)
        if days <= 0:
            return
        state = store.load(STATE)
        state.setdefault(EXPIRING, []).append([channel_id, message_id, time.time() + days * 86400])
        store.save(STATE, state)

    async def expire_notices(self) -> None:
        """Remove the watchlist posts whose time is up."""
        state = store.load(STATE)
        now = time.time()
        due = [x for x in state.get(EXPIRING, []) if x[2] <= now]
        if not due:
            return
        gone = []
        for channel_id, message_id, _ in due:
            channel = self.bot.text_channel(channel_id)
            try:
                if channel is not None:
                    await channel.get_partial_message(message_id).delete()
                gone.append(message_id)
            except discord.NotFound:
                gone.append(message_id)
            except discord.Forbidden:
                log.warning("Pingwin can't remove its old watchlist posts in #%s", getattr(channel, "name", "?"))
                gone.append(message_id)  # it won't be able to later either
            except discord.HTTPException as e:
                log.info("Couldn't remove an old watchlist post yet: %s", e)  # tried again next time
        state = store.load(STATE)
        state[EXPIRING] = [x for x in state.get(EXPIRING, []) if x[1] not in gone]
        for key, post in list(state.get(NOTICES, {}).items()):
            if post.get("message") in gone:
                del state[NOTICES][key]  # its post is gone: the next addition starts a new one
        store.save(STATE, state)
