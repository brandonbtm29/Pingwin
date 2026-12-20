"""Settings for Pingwin's optional features, defined once as a schema.

The same schema is used to read config.toml, to validate edits, and to draw the forms on the
dashboard's Features tab, so adding a setting means adding one line here.

Field types:
    toggle    true/false
    channel   a channel ID (shown as a channel picker)
    role      a role name (shown as a role picker; "" means none)
    number    a whole number with min/max
    text      one line of text
    textarea  several lines of text
    select    one of a few fixed choices
    secret    stored in secrets.env (never in config.toml), shown as set/not set
    rows      a list of rows; each row has its own columns (text, role, channel, tags)
"""

from __future__ import annotations

import re
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import ConfigError


def F(key: str, type_: str, label: str, default: Any = None, help: str = "", **extra: Any) -> dict[str, Any]:  # noqa: A002
    return {"key": key, "type": type_, "label": label, "default": default, "help": help, **extra}


SECTIONS: list[dict[str, Any]] = [
    {
        "key": "bot",
        "title": "General",
        "description": "Settings shared by the features below.",
        "fields": [
            F(
                "timezone",
                "text",
                "Time zone",
                "America/New_York",
                "For members who haven't picked their own with /pingwin timezone set. A name like America/New_York.",
            ),
        ],
    },
    {
        "key": "events",
        "title": "Event reminders",
        "description": "When someone creates a Discord Event, Pingwin pings the roles whose keywords match "
        "its name or description, then reminds them before it starts. Add as many reminders as you like.",
        "see_also": [
            {"key": "movienight", "text": "🗳️ Vote nudges for movie night reminders: in Movie night, under Polls"}
        ],
        "fields": [
            F("enabled", "toggle", "Turn on event reminders", False),
            F("channel", "channel", "Post in", None, "For example #events."),
            F("announce_new", "toggle", "Announce new events", True),
            F("remind_minutes", "number", "First reminder: minutes before (0 = none)", 60, min=0, max=10080),
            F(
                "reminders",
                "rows",
                "More reminders (days, hours or minutes before)",
                [],
                "Add as many as you like, like 1 day, 2 hours or 15 min before. Keywords limit one to some events "
                "(blank = every event). The message can use {event}, {when}, {poll} and {nudge}: for movie nights, "
                "{poll} is where the vote stands (or tonight's franchise part) and {nudge} is the vote nudge. "
                "Blank = the usual reminder with those added. If Pingwin was off and several are due, only the "
                "nearest one is sent.",
                add_label="+ Add a reminder",
                empty="No extra reminders yet. For example: 1 day before, only events with MMM, with {poll} in "
                "the message.",
                columns=[
                    {"key": "before", "type": "text", "label": "How long before"},
                    {"key": "keywords", "type": "tags", "label": "Only events with (blank = all)"},
                    {"key": "message", "type": "text", "label": "Message (optional)"},
                    {"key": "ping", "type": "toggle", "label": "Ping"},
                ],
            ),
            F("remind_at_start", "toggle", "Post when it starts", True),
            F(
                "replace_old",
                "toggle",
                "Keep one message per event",
                True,
                "Each new post about an event (reminder, starting now, next date) deletes the last one, so it stays "
                "at the bottom and the channel doesn't fill up.",
            ),
            F(
                "keep_local_time",
                "toggle",
                "Keep repeating events at their local time",
                True,
                "Discord keeps repeating events at the same UTC time, so they move an hour when the clocks change. "
                "Pingwin moves them back. Needs the Manage Events permission.",
            ),
            F(
                "movie_cards",
                "toggle",
                "Show the movie in movie night posts",
                True,
                "Poster, IMDb link, rating and runtime: the franchise's next part for a franchise series, or "
                "the movie leading the vote.",
            ),
            F(
                "post_next",
                "toggle",
                "Say when a repeating event's next one is",
                True,
                "When a weekly event like MMM is over, Pingwin posts its next date (no pings).",
            ),
            F("ping_interested", "toggle", "Also ping people who clicked Interested", False),
            F(
                "rules",
                "rows",
                "Which roles to ping",
                [],
                "An event pings a role when its name has one of that role's keywords as a whole word (any case; "
                "game also matches Games). The description is only checked when nothing matches the name.",
                add_label="+ Add a role",
                columns=[
                    {"key": "role", "type": "role", "label": "Role"},
                    {"key": "keywords", "type": "tags", "label": "Keywords (comma separated)"},
                ],
            ),
        ],
    },
    {
        "key": "birthdays",
        "title": "Birthdays",
        "description": "Members add theirs with /pingwin birthday set (month and day only). Pingwin posts a shout-out "
        "that morning.",
        "fields": [
            F("enabled", "toggle", "Turn on birthdays", False),
            F("channel", "channel", "Post in", None, "For example #birthdays."),
            F("hour", "number", "Post at this hour (0-23, in each member's own time zone)", 9, min=0, max=23),
            F(
                "message",
                "textarea",
                "Message",
                "🎂 Happy birthday {mentions}! 🎉",
                "{mentions} becomes the birthday people.",
            ),
            F("ping_role", "role", "Also ping this role", "", "Optional, for example Birthday Brigade."),
            F(
                "others",
                "rows",
                "Birthdays of people without Discord",
                [],
                "Friends who aren't on Discord, or stars from our movies. They share one ⭐ Star birthdays message "
                "in the same channel (no pings): today's birthdays with their age (or the age they'd be, and how "
                "old they were when they died), the movie nights we've seen them in, and who's coming up. Dates "
                "like Sep 2, 9/2 or 1964-09-02; the year gives their age.",
                add_label="+ Add a person",
                empty="Nobody yet. Add a friend without Discord, or a star from our movies.",
                columns=[
                    {"key": "name", "type": "text", "label": "Name"},
                    {"key": "date", "type": "text", "label": "Birthday"},
                    {"key": "note", "type": "text", "label": "Note (optional, e.g. Neo in The Matrix)"},
                    {"key": "died", "type": "text", "label": "Died (date or year, optional)"},
                ],
            ),
            F(
                "others_message",
                "text",
                "Birthday line",
                "🎉 Happy birthday to **{name}**{age}!{note}",
                "{name}, {age} (like ', 62 today', or ', who would have been 53' if they've died) and {note} are "
                "filled in.",
            ),
            F(
                "stars_board",
                "toggle",
                "Keep them in one Star birthdays message",
                True,
                "Pingwin edits it every morning, and on someone's birthday deletes it and posts it again at the "
                "bottom so people get notified. Off = a separate message on each birthday.",
            ),
            F(
                "stars_days",
                "number",
                "Show birthdays coming up in the next (days)",
                14,
                "Nothing further ahead is listed, for example 7 for a week.",
                min=1,
                max=60,
                show_if={"stars_board": [True]},
            ),
            F("birthday_role", "role", "Give this role for the day", "", "Optional."),
        ],
    },
    {
        "key": "movienight",
        "title": "Movie night",
        "description": "Watchlists, polls that close at showtime, Rate it buttons and the movie pages. Each series "
        "has its own watchlist, plus a General one.",
        "see_also": [
            {
                "key": "events",
                "text": "⏰ Reminders before movie nights (how many, and how long before): Event reminders",
            },
            {"href": "/movies", "text": "🍿 Watchlists, history and reviews: the movie pages"},
        ],
        "fields": [
            F("enabled", "toggle", "Turn on movie night", False),
            F(
                "series",
                "rows",
                "Series",
                [],
                "With a showtime (like Mon 8:30pm), polls close when the movie starts. Franchise queue: the series "
                "works through one franchise's movies in order, and polls pick the next franchise.",
                add_label="+ Add a series",
                columns=[
                    {"key": "name", "type": "text", "label": "Short name (e.g. MM)"},
                    {"key": "full_name", "type": "text", "label": "Full name (e.g. Movie Mondays)"},
                    {"key": "role", "type": "role", "label": "Role to ping"},
                    {"key": "channel", "type": "channel", "label": "Channel"},
                    {"key": "showtime", "type": "text", "label": "Showtime"},
                    {"key": "franchises", "type": "toggle", "label": "Franchise queue"},
                    {"key": "ranked", "type": "toggle", "label": "Ranked polls"},
                    {"key": "auto_poll", "type": "toggle", "label": "Post the next poll by itself"},
                ],
            ),
            F(
                "vote_nudges",
                "rows",
                "Vote nudges in reminders",
                [
                    {"below": "4", "message": "Only {votes} people have voted so far! Get yours in at {polls} 🗳️"},
                    {"below": "7", "message": "{votes} votes so far. There's still time to vote in {polls}!"},
                ],
                "Event reminders for a movie night say where the vote stands. With fewer votes than a row's number, "
                "its message is added too (the lowest row that applies). {votes} and {polls} are filled in.",
                add_label="+ Add a nudge",
                columns=[
                    {"key": "below", "type": "text", "label": "Fewer than this many votes"},
                    {"key": "message", "type": "text", "label": "Message"},
                ],
                group="Polls",
            ),
            F(
                "announce_channel",
                "channel",
                "Announcements go to",
                None,
                "Franchise queue posts (tonight's part, a finished franchise) and new watchlist suggestions, "
                "for example #events. Blank = each series' own channel. Rate it buttons stay in the series' "
                "channel, and polls go where *Polls go to* says.",
            ),
            F(
                "watchlist_posts",
                "select",
                "Watchlist additions",
                "daily",
                "A new message notifies people each time; an edited one doesn't.",
                options=[
                    ["daily", "One post per watchlist per day, updated as movies are added"],
                    ["each", "A new post for every movie"],
                    ["off", "Don't post them"],
                ],
                half=True,
            ),
            F(
                "watchlist_posts_days",
                "number",
                "Remove watchlist posts after (days, 0 = keep)",
                7,
                "The watchlists stay on the movie pages and in /pingwin movie list.",
                min=0,
                max=90,
                half=True,
            ),
            # ---- voice check
            F(
                "voice_check",
                "toggle",
                "Notice movie nights in voice",
                False,
                "From 15 minutes before each showtime, Pingwin notes who's in the movie night's voice channel (the "
                "series' Discord Event channel, or the busiest one). If enough people stay long enough and the night "
                "isn't in the history yet, the movie mods get a card asking which movie it was. Only who and how "
                "long, never audio.",
                group="Voice check",
            ),
            F(
                "voice_min_people",
                "number",
                "At least this many people",
                3,
                min=1,
                max=50,
                group="Voice check",
                half=True,
                show_if={"voice_check": [True]},
            ),
            F(
                "voice_min_minutes",
                "number",
                "For at least (minutes)",
                45,
                min=5,
                max=300,
                group="Voice check",
                half=True,
                show_if={"voice_check": [True]},
            ),
            F(
                "polls_channel",
                "channel",
                "Polls go to",
                None,
                "Where Pingwin posts movie polls, like #polls. Blank = each series' own channel. Pingwin also reads "
                "the polls there (like Horror or Not Horror, then a movie for each) for event reminders and to "
                "suggest which movie a night was. A poll that names a series (like FFF) only counts for that one.",
                group="Polls",
            ),
            # ---- who can do what
            F(
                "mod_role",
                "role",
                "Movie mods",
                "",
                "Members with this role run movie night without the rest of the dashboard: they approve movie "
                "requests (in Discord or on the movie pages) and get the movie pages' Admin tools. "
                "Server admins always can.",
                group="Who can do what",
            ),
            F(
                "nominate",
                "select",
                "Who can nominate",
                "everyone",
                options=[["everyone", "Everyone"], ["role", "Members with a role"], ["mods", "Mods only"]],
                group="Who can do what",
                half=True,
            ),
            F(
                "nominate_role",
                "role",
                "Which role",
                "",
                group="Who can do what",
                half=True,
                show_if={"nominate": ["role"]},
            ),
            F(
                "run_polls",
                "select",
                "Who can start polls",
                "mods",
                options=[["mods", "Mods only"], ["role", "Members with a role"], ["everyone", "Everyone"]],
                group="Who can do what",
                half=True,
            ),
            F(
                "run_role",
                "role",
                "Which role",
                "",
                group="Who can do what",
                half=True,
                show_if={"run_polls": ["role"]},
            ),
            F(
                "max_per_person",
                "number",
                "Per-person limit (0 = none)",
                3,
                min=0,
                max=50,
                group="Who can do what",
                half=True,
            ),
            F(
                "approvals",
                "toggle",
                "Members' changes need a mod's OK",
                True,
                "Nominations, removals, watched marks and history fixes. Mods' own changes go straight through.",
                group="Who can do what",
            ),
            F(
                "approval_channel",
                "channel",
                "Approval cards go to",
                None,
                "Blank = the approval channel under Welcome.",
                group="Who can do what",
                show_if={"approvals": [True]},
            ),
            # ---- polls
            F(
                "pick",
                "select",
                "Movies in a poll",
                "choose",
                options=[
                    ["choose", "Whoever starts it picks (or types them in)"],
                    ["oldest", "Oldest nominations"],
                    ["random", "Random nominations"],
                    ["carryover", "Last poll's movies, the one we watched swapped for a random one"],
                    ["by_list", "Random, a set number from each watchlist list"],
                    ["by_genre", "Random, a set number from each IMDb genre"],
                ],
                group="Polls",
                half=True,
            ),
            F(
                "poll_options",
                "number",
                "How many Pingwin picks (2-10)",
                10,
                "For oldest or random. Picking by hand allows up to 10.",
                min=2,
                max=10,
                group="Polls",
                half=True,
            ),
            F(
                "pick_mix",
                "rows",
                "Mix for random by list or genre",
                [],
                "How many movies each poll gets from each watchlist list (like Horror) or IMDb genre (like Comedy), "
                "for the two random-mix choices. Up to 10 in all.",
                add_label="+ Add a list or genre",
                columns=[
                    {"key": "name", "type": "text", "label": "List or genre"},
                    {"key": "count", "type": "text", "label": "How many"},
                ],
                group="Polls",
            ),
            F(
                "auto_pick",
                "select",
                "Automatic polls pick",
                "carryover",
                "For series with Post the next poll by itself. Last poll's movies: the movie we watched gives way to a "
                "random one from the same watchlist list.",
                options=[
                    ["carryover", "Last poll's movies, the one we watched swapped for a random one"],
                    ["random", "Random nominations"],
                    ["oldest", "Oldest nominations"],
                    ["by_list", "Random, a set number from each watchlist list"],
                    ["by_genre", "Random, a set number from each IMDb genre"],
                ],
                group="Polls",
                half=True,
            ),
            F(
                "auto_poll_minutes",
                "number",
                "Post the next poll (minutes after showtime)",
                90,
                "It also waits until a movie mod has answered that night's Did ... happen? card.",
                min=0,
                max=1440,
                group="Polls",
                half=True,
            ),
            F(
                "poll_hours",
                "number",
                "Length in hours",
                24,
                "Used when a series has no showtime.",
                min=1,
                max=768,
                group="Polls",
                half=True,
            ),
            F(
                "tie",
                "select",
                "On a tie",
                "mods",
                options=[["mods", "A mod decides"], ["random", "Pick one at random"]],
                group="Polls",
                half=True,
            ),
            F("multiple", "toggle", "Let people vote for more than one", False, group="Polls", half=True),
            F(
                "ranked_choices",
                "number",
                "Ranked polls: choices to rank (2-5)",
                3,
                "The usual for a ranked poll (a series with Ranked polls ticked, or poll-type Ranked): people rank "
                "their top picks, and the count is an instant runoff. Each poll can set its own with How many to "
                "rank (/pingwin movie poll's ranks).",
                min=2,
                max=5,
                group="Polls",
                half=True,
            ),
            F(
                "poll_details",
                "toggle",
                "Point polls to the movie details",
                True,
                "Each poll mentions /pingwin movie pollinfo, which sends whoever uses it the movies' IMDb links, "
                "ratings, runtimes, genres and short plots (only they see it).",
                group="Polls",
                half=True,
            ),
            F(
                "mark_watched",
                "toggle",
                "Ask the movie mods to confirm the winner",
                True,
                "After the showing, the mods get a card: confirming adds it to the history and marks it watched. "
                "Skipped weeks stay out of the history.",
                group="Polls",
                half=True,
            ),
            F(
                "queue_announce_hours",
                "number",
                "Announce a franchise's next part (hours before showtime)",
                6,
                min=0,
                max=72,
                group="Polls",
            ),
            # ---- ratings
            F("rate", "toggle", "Post a Rate it button after each movie", True, group="Ratings", half=True),
            F(
                "rate_hours",
                "number",
                "Ratings stay open for (hours)",
                48,
                min=1,
                max=336,
                group="Ratings",
                half=True,
                show_if={"rate": [True]},
            ),
            F(
                "voice_ratings",
                "toggle",
                "Rate by voice message",
                True,
                "Instead of typing, people can send Pingwin a voice message: in a DM, or as a reply to the Rate it "
                "post. This PC turns it into text with Whisper (free, and the recording never leaves the PC; about "
                "0.5 GB downloads the first time). They check the score and words, then tap Save.",
                group="Ratings",
                show_if={"rate": [True]},
            ),
            # ---- movie details
            F(
                "OMDB_API_KEY",
                "secret",
                "OMDb API key",
                None,
                "Free at omdbapi.com/apikey.aspx. Adds posters, genres, directors and IMDb ratings.",
                group="Movie details",
            ),
            F(
                "auto_details",
                "toggle",
                "Fill in missing details in the background",
                True,
                group="Movie details",
                half=True,
            ),
            F(
                "omdb_daily",
                "number",
                "OMDb requests per day",
                800,
                "The free key allows 1,000.",
                min=30,
                max=100000,
                group="Movie details",
                half=True,
                show_if={"auto_details": [True]},
            ),
        ],
    },
    {
        "key": "gameday",
        "title": "Game day sign-ups",
        "description": "/pingwin gameday create posts a 'Who's in?' card with buttons, then reminds everyone "
        "who said yes.",
        "fields": [
            F("enabled", "toggle", "Turn on game day sign-ups", False),
            F(
                "channel",
                "channel",
                "Post game days in",
                None,
                "For example #events. Blank = wherever /pingwin gameday is run.",
            ),
            F("role", "role", "Ping this role for new game days", "", "For example Gamer."),
            F("remind_minutes", "number", "Remind sign-ups this many minutes before (0 = don't)", 60, min=0, max=1440),
        ],
    },
    {
        "key": "streams",
        "title": "Stream alerts",
        "description": "Pingwin posts once when a streamer goes live: on Twitch, on YouTube, or with Go Live "
        "(screen share) in a Discord voice channel.",
        "fields": [
            F("enabled", "toggle", "Turn on stream alerts", False),
            F(
                "discord_live",
                "toggle",
                "Alert when they Go Live in a Discord voice channel",
                True,
                "Needs only their Discord username below; no keys.",
            ),
            F("channel", "channel", "Post in", None, "For example #stream."),
            F("role", "role", "Ping this role", "", "For example Stream Squad."),
            F("check_minutes", "number", "Check every (minutes)", 3, min=2, max=60),
            F(
                "message",
                "textarea",
                "Message",
                "🔴 **{name}** is live! {title}\n{links}",
                "{name}, {title}, {game} and {links} are filled in.",
            ),
            F(
                "streamers",
                "rows",
                "Streamers",
                [],
                "Their Discord username for Go Live alerts, and/or Twitch login and YouTube handle (like @name).",
                columns=[
                    {"key": "name", "type": "text", "label": "Name"},
                    {"key": "discord", "type": "text", "label": "Discord username"},
                    {"key": "twitch", "type": "text", "label": "Twitch login"},
                    {"key": "youtube", "type": "text", "label": "YouTube handle"},
                ],
            ),
            F(
                "TWITCH_CLIENT_ID",
                "secret",
                "Twitch client ID",
                None,
                "From dev.twitch.tv/console → Register Your Application (Category: Other).",
            ),
            F("TWITCH_CLIENT_SECRET", "secret", "Twitch client secret", None),
            F(
                "YOUTUBE_API_KEY",
                "secret",
                "YouTube API key",
                None,
                "From console.cloud.google.com → APIs & Services → enable YouTube Data API v3 → Credentials.",
            ),
        ],
    },
    {
        "key": "attendance",
        "title": "Event attendance and Frumples",
        "description": "Pingwin takes attendance at Discord Events: everyone who stays in the event's voice channel "
        'long enough counts, and in-person events get an "I\'m here" button. When the event ends it adds Frumples '
        "in UnbelievaBoat and posts a recap.",
        "fields": [
            F("enabled", "toggle", "Turn on attendance", False),
            F(
                "channel",
                "channel",
                "Post check-in buttons in",
                None,
                "For example #events. Recaps go here too unless you pick a channel for them.",
            ),
            F(
                "recap_channel",
                "channel",
                "Post recaps in",
                None,
                "Who came and what they got, and any payouts that failed. For example your mod log. "
                "Empty = the check-in channel.",
            ),
            F(
                "payout_channel",
                "channel",
                "Post payouts in",
                None,
                "A message whenever Pingwin adds Frumples (or takes them back), like UnbelievaBoat's add-money "
                "replies. For example the channel where people check their balance. Empty = no payout messages.",
            ),
            F("currency", "text", "Currency name", "Frumples"),
            F("amount", "number", "Frumples per event attended", 10, min=0, max=100000),
            F(
                "rewards",
                "rows",
                "Frumples by event",
                [],
                "An event uses the first row whose keywords are in its name as whole words (any case; game also "
                "matches Games), like the event reminders' roles. The description only counts when no row matches "
                "the name. 0 = don't take attendance at those events. Also count people in: tick the voice channels "
                "people gather in; Pingwin counts those and the event's own (none ticked = just the event's own).",
                add_label="+ Add events",
                columns=[
                    {"key": "keywords", "type": "tags", "label": "Event name has (comma separated)"},
                    {"key": "amount", "type": "number", "label": "Frumples (0 = skip)"},
                    {"key": "voice", "type": "voices", "label": "Also count people in"},
                ],
            ),
            F(
                "unlisted",
                "select",
                "Events that match no row",
                "usual",
                options=[
                    ["usual", "Take attendance and pay the Frumples per event above"],
                    ["skip", "Don't take attendance"],
                ],
            ),
            F("host_bonus", "number", "Extra for the host (whoever created the event)", 0, min=0, max=100000),
            F(
                "min_minutes",
                "number",
                "Minutes in the voice channel to count (shorter events need half their length)",
                30,
                min=1,
                max=600,
            ),
            F(
                "checkin",
                "select",
                '"I\'m here" button',
                "external",
                options=[
                    ["external", "Only for in-person events (location set to Somewhere Else)"],
                    ["all", "For every event"],
                    ["off", "Never"],
                ],
            ),
            F(
                "require_code",
                "toggle",
                "Check-in needs a code the host announces (they get it with /pingwin attendance code)",
                False,
            ),
            F(
                "payout",
                "select",
                "Pay Frumples",
                "unbelievaboat",
                options=[["unbelievaboat", "Into UnbelievaBoat balances"], ["off", "Don't pay; just keep attendance"]],
            ),
            F(
                "approve",
                "toggle",
                "A mod approves each event's payout",
                False,
                "When an event ends, Pingwin posts who it counted in *Post recaps in* with Pay and Skip buttons, and "
                "pings the event's host, instead of paying straight away. Skip if someone already paid by hand.",
            ),
            F(
                "balance",
                "select",
                "UnbelievaBoat balance to add to",
                "cash",
                options=[["cash", "Cash"], ["bank", "Bank"]],
            ),
            F(
                "UNBELIEVABOAT_TOKEN",
                "secret",
                "UnbelievaBoat API token",
                None,
                "unbelievaboat.com/applications → with New application picked, paste your bot's client ID (Discord "
                "Developer Portal → General Information → Application ID) → copy the token, then open its Authorize "
                "link and add it to your server with the Economy permission.",
            ),
        ],
    },
    {
        "key": "welcome",
        "title": "Welcome and approval",
        "description": "New members get a welcome message, and mods get a card with Approve and Deny buttons. "
        "Approving gives the member's role. Needs the Server Members intent.",
        "needs": ["members"],
        "fields": [
            F("enabled", "toggle", "Turn on welcome and approval", False),
            F("welcome_channel", "channel", "Welcome new members in", None, "For example #welcome."),
            F(
                "welcome_message",
                "textarea",
                "Welcome message",
                "Welcome {mention}! 👋 A mod will let you in shortly.",
                "{mention} and {name} are filled in.",
            ),
            F("approval_channel", "channel", "Approval cards go to", None, "A mod-only channel.", create="approvals"),
            F("approve_role", "role", "Approving gives this role", "Friend"),
            F("mod_role", "role", "Who can approve", "", "Blank = anyone with the Manage Roles permission."),
            F("approved_channel", "channel", "Announce approved members in", None, "Optional."),
            F("approved_message", "textarea", "Announcement", "Say hi to {mention}! 🎉"),
            F(
                "deny_action",
                "select",
                "Deny button",
                "nothing",
                options=[["nothing", "Just mark the card"], ["kick", "Kick the member (needs Kick Members)"]],
            ),
        ],
    },
    {
        "key": "modlog",
        "title": "Mod log",
        "description": "Records server activity in a private channel. Needs the Server Members intent, and the "
        "Message Content intent for message edits and deletes.",
        "needs": ["members"],
        "fields": [
            F("enabled", "toggle", "Turn on the mod log", False),
            F("channel", "channel", "Log channel", None, "A mod-only channel.", create="mod-log"),
            F("joins", "toggle", "Joins", True),
            F("leaves", "toggle", "Leaves, kicks and bans", True),
            F("roles", "toggle", "Role changes", True),
            F("ignore_menu_roles", "toggle", "Skip ping-menu roles (they change often)", True),
            F("messages", "toggle", "Deleted messages (needs Message Content)", True),
            F(
                "edits",
                "toggle",
                "Edited messages too",
                False,
                "Every typo fix shows up, so this is off unless you need it. Quick fixes (within 10 minutes of "
                "posting, or only a few characters changed) are skipped either way.",
            ),
            F(
                "skip_channels",
                "text",
                "Don't log messages in these channels",
                "",
                "Channel names, comma separated, like bots, music. Mod-only channels and Pingwin's own posts are "
                "never logged.",
            ),
        ],
    },
]

SECTION_BY_KEY = {s["key"]: s for s in SECTIONS}
_SLUG = re.compile(r"[^a-z0-9]+")


def slug(text: str) -> str:
    return _SLUG.sub("-", text.casefold()).strip("-")[:40] or "series"


def _where(section: dict, field: dict) -> str:
    return f"{section['title']} → {field['label']}"


def _parse_value(section: dict, field: dict, raw: Any) -> Any:
    t = field["type"]
    if raw is None:
        raw = field["default"]
    if t == "toggle":
        return bool(raw)
    if t == "channel":
        if raw in (None, "", 0, "0"):
            return None
        try:
            return int(raw)
        except (TypeError, ValueError) as e:
            raise ConfigError(f"{_where(section, field)}: not a channel ID ({raw!r})") from e
    if t in ("role", "text", "textarea"):
        value = "" if raw is None else str(raw)
        return value.strip() if t != "textarea" else value
    if t == "number":
        try:
            value = int(raw)
        except (TypeError, ValueError) as e:
            raise ConfigError(f"{_where(section, field)}: must be a whole number") from e
        lo, hi = field.get("min"), field.get("max")
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            raise ConfigError(f"{_where(section, field)}: must be between {lo} and {hi}")
        return value
    if t == "select":
        allowed = [o[0] for o in field["options"]]
        if raw not in allowed:
            raise ConfigError(f"{_where(section, field)}: must be one of {', '.join(allowed)}")
        return raw
    if t == "rows":
        if not isinstance(raw, list):
            raise ConfigError(f"{_where(section, field)}: must be a list")
        rows = []
        for item in raw:
            if not isinstance(item, dict):
                raise ConfigError(f"{_where(section, field)}: each row must be a table")
            row = {}
            for col in field["columns"]:
                v = item.get(col["key"])
                if col["type"] == "tags":
                    if isinstance(v, str):
                        v = [p for p in (x.strip() for x in v.split(",")) if p]
                    row[col["key"]] = tuple(str(x).strip() for x in (v or []) if str(x).strip())
                elif col["type"] == "voices":
                    row[col["key"]] = _channel_ids(v)
                elif col["type"] in ("channel", "voice"):
                    row[col["key"]] = _parse_value(section, {**field, "type": "channel", "default": None}, v)
                elif col["type"] == "toggle":
                    row[col["key"]] = v is True or str(v).strip().casefold() in ("true", "1", "yes", "on")
                elif col["type"] == "number":
                    row[col["key"]] = _row_number(section, field, col, v)
                else:
                    row[col["key"]] = "" if v is None else str(v).strip()
            if any(row.values()):
                rows.append(SimpleNamespace(**row))
        return tuple(rows)
    if t == "secret":
        return None  # secrets are read from the environment, see Features.secret()
    raise ConfigError(f"Unknown field type {t}")


class Features:
    """Parsed feature settings: features.events.enabled, features.movienight.series, ..."""

    def __init__(self, sections: dict[str, SimpleNamespace]) -> None:
        self._sections = sections
        for key, ns in sections.items():
            setattr(self, key, ns)

    @property
    def needs_members(self) -> bool:
        return bool(self.welcome.enabled or self.modlog.enabled)

    @property
    def needs_message_content(self) -> bool:
        return bool(self.modlog.enabled and (self.modlog.messages or getattr(self.modlog, "edits", False)))

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.bot.timezone)

    @staticmethod
    def secret(name: str) -> str:
        import os

        return os.environ.get(name, "").strip()

    def as_json(self) -> dict[str, dict[str, Any]]:
        """Values for the dashboard: IDs as strings, rows as lists of dicts."""
        out: dict[str, dict[str, Any]] = {}
        for section in SECTIONS:
            ns = self._sections[section["key"]]
            values: dict[str, Any] = {}
            for field in section["fields"]:
                v = getattr(ns, field["key"], None)
                if field["type"] == "channel":
                    values[field["key"]] = str(v) if v else ""
                elif field["type"] == "secret":
                    values[field["key"]] = bool(self.secret(field["key"]))
                elif field["type"] == "rows":
                    rows = []
                    for r in v or ():
                        row = {}
                        for col in field["columns"]:
                            cv = getattr(r, col["key"])
                            if col["type"] == "tags":
                                cv = ", ".join(cv)
                            elif col["type"] == "voices":
                                cv = [str(c) for c in _channel_ids(cv)]
                            elif col["type"] in ("channel", "voice"):
                                cv = str(cv) if cv else ""
                            elif col["type"] == "toggle":
                                cv = bool(cv)
                            row[col["key"]] = cv
                        rows.append(row)
                    values[field["key"]] = rows
                else:
                    values[field["key"]] = v
            out[section["key"]] = values
        return out


def parse_features(data: dict[str, Any]) -> Features:
    sections: dict[str, SimpleNamespace] = {}
    for section in SECTIONS:
        raw = data.get(section["key"], {})
        if not isinstance(raw, dict):
            raise ConfigError(f"[{section['key']}] must be a table")
        values = {f["key"]: _parse_value(section, f, raw.get(f["key"])) for f in section["fields"]}
        sections[section["key"]] = SimpleNamespace(**values)
    features = Features(sections)
    try:
        ZoneInfo(features.bot.timezone)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ConfigError(f"General → Time zone: unknown time zone {features.bot.timezone!r}") from e
    from .timeparse import next_weekly

    for s in features.movienight.series:
        if getattr(s, "showtime", "") and next_weekly(s.showtime, datetime.now(features.tz)) is None:
            raise ConfigError(f"Movie night → Series: can't read the showtime {s.showtime!r} (try Mon 8:30pm)")
    keys = [slug(s.name) for s in features.movienight.series if s.name]
    if len(set(keys)) != len(keys):
        raise ConfigError("Movie night → Series: two series have the same name")
    return features


def _channel_ids(v: Any) -> tuple[int, ...]:
    """Channel IDs from a list, a comma-separated string or a single ID (as saved before it was a list)."""
    items = v if isinstance(v, (list, tuple)) else str(v or "").replace(",", " ").split()
    out: list[int] = []
    for x in items:
        s = str(x).strip()
        if s.isdigit() and int(s) > 0 and int(s) not in out:
            out.append(int(s))
    return tuple(out)


def _row_number(section, field: dict[str, Any], col: dict[str, Any], v: Any) -> int:
    """A whole number of 0 or more in a table row; blank is 0."""
    text = "" if v is None else str(v).strip()
    try:
        n = int(text) if text else 0
    except ValueError:
        n = -1
    if n < 0:
        where = _where(section, field) if section else field["label"]
        raise ConfigError(f"{where}: {col['label']} must be a whole number, 0 or more")
    return n


def to_toml_value(field: dict[str, Any], value: Any) -> Any:
    """Turn a dashboard value into what config.toml stores."""
    t = field["type"]
    if t == "toggle":
        return bool(value)
    if t == "channel":
        return int(value) if str(value or "").strip().isdigit() else 0
    if t == "number":
        try:
            return int(value)
        except (TypeError, ValueError) as e:
            raise ConfigError(f"{field['label']}: must be a whole number") from e
    if t == "rows":
        rows = []
        for item in value or []:
            row = {}
            for col in field["columns"]:
                v = item.get(col["key"], "")
                if col["type"] == "tags":
                    v = [p.strip() for p in str(v).split(",") if p.strip()]
                elif col["type"] == "voices":
                    v = list(_channel_ids(v))
                elif col["type"] in ("channel", "voice"):
                    v = int(v) if str(v or "").strip().isdigit() else 0
                elif col["type"] == "toggle":
                    v = v is True or str(v).strip().casefold() in ("true", "1", "yes", "on")
                elif col["type"] == "number":
                    v = _row_number(None, field, col, v)
                else:
                    v = str(v or "").strip()
                row[col["key"]] = v
            if any(v for k, v in row.items() if k not in ("franchises", "ranked")):
                rows.append(row)
        return rows
    return "" if value is None else str(value)
