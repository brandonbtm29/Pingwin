"""Posting a message as Pingwin from its own PC (python -m pingwin.say and /api/say)."""

import asyncio
from types import SimpleNamespace as NS

import discord
import pytest
from test_dashboard_fixes import KEY, OWNER, make_bot, make_guild, run, signed_in
from test_remote import PUBLIC, data  # noqa: F401  (data is an autouse fixture)

from pingwin import say
from pingwin.dashboard import server

NOTE = "🍿 Movie night is back next week!"


class Channel:
    def __init__(self, cid, name, can_post=True):
        self.id, self.name, self.can_post = cid, name, can_post
        self.sent = []
        self.error = None

    def permissions_for(self, me):
        return NS(view_channel=True, send_messages=self.can_post)

    async def send(self, text, *, allowed_mentions):
        await asyncio.sleep(0)  # let another request in, like a real send
        if self.error:
            raise self.error
        self.sent.append((text, allowed_mentions.to_dict()))
        return NS(jump_url="https://discord.example/1/2/3")


def bot_with(*channels, active=True, full_access=False):
    guild = make_guild()
    guild.me = NS()
    guild.text_channels = list(channels)
    bot = make_bot(guild, full_access=full_access)
    bot.is_active = active
    bot.coordinator = NS(leader="MAIN-PC")
    return bot


async def ask(client, headers=OWNER, **payload):
    r = await client.post("/api/say", json=payload, headers=headers)
    return r.status, await r.json()


def test_nothing_is_posted_until_the_code_comes_back():
    movies = Channel(5, "movies")

    async def scenario(client, app):
        status, shown = await ask(client, channel="#movies", text=NOTE)
        assert status == 200 and movies.sent == []
        assert shown["channel"] == "movies" and shown["text"] == NOTE and shown["mentions"] == []
        for wrong in ("", "nope", None, True):
            status, _ = await ask(client, channel="movies", text=NOTE, code=wrong)
            assert status == 409 and movies.sent == []
        status, done = await ask(client, channel="movies", text=NOTE, code=shown["code"])
        assert status == 200 and done["url"] and [t for t, _ in movies.sent] == [NOTE]

    run(scenario, bot_with(movies))


def test_a_code_only_fits_the_text_and_channel_it_was_shown_for():
    movies, general = Channel(5, "movies"), Channel(6, "general")

    async def scenario(client, app):
        code = (await ask(client, channel="movies", text=NOTE))[1]["code"]
        assert (await ask(client, channel="movies", text=NOTE + "!", code=code))[0] == 409
        assert (await ask(client, channel="general", text=NOTE, code=code))[0] == 409
        assert movies.sent == [] and general.sent == []

    run(scenario, bot_with(movies, general))


def test_it_never_pings():
    movies = Channel(5, "movies")
    text = "@everyone @here <@&77> <@88> <@!88> hello"

    async def scenario(client, app):
        shown = (await ask(client, channel="movies", text=text))[1]
        assert shown["mentions"] == ["@everyone", "@here", "<@&77>", "<@88>", "<@!88>"]
        await ask(client, channel="movies", text=text, code=shown["code"])
        assert movies.sent == [(text, {"parse": []})]  # Discord notifies nobody

    run(scenario, bot_with(movies))


def test_only_this_pc_can_use_it():
    movies = Channel(5, "movies")

    async def scenario(client, app):
        code = say.code_for(5, NOTE)
        for headers in (
            signed_in(app),  # an admin with full access, from outside
            signed_in(app, "member"),
            {"X-Pingwin": "1"},  # no key
            {"Cookie": OWNER["Cookie"]},  # another website, without the header
        ):
            status, _ = await ask(client, headers, channel="movies", text=NOTE, code=code)
            assert status in (401, 403)
        r = await client.post("/api/say", json={"channel": "movies"}, headers={**PUBLIC, **OWNER})
        assert r.status in (401, 403)  # this PC's key doesn't work through Funnel
        assert movies.sent == []

    run(scenario, bot_with(movies, full_access=True))


def test_a_standby_pc_refuses():
    movies = Channel(5, "movies")

    async def scenario(client, app):
        status, body = await ask(client, channel="movies", text=NOTE, code=say.code_for(5, NOTE))
        assert status == 409 and "MAIN-PC" in body["error"] and movies.sent == []

    run(scenario, bot_with(movies, active=False))


def test_the_same_message_doesnt_go_out_twice():
    movies = Channel(5, "movies")

    async def scenario(client, app):
        send = {"channel": "movies", "text": NOTE, "code": say.code_for(5, NOTE)}
        both = await asyncio.gather(ask(client, **send), ask(client, **send))
        assert sorted(status for status, _ in both) == [200, 409] and len(movies.sent) == 1

    run(scenario, bot_with(movies))


def test_when_discord_fails():
    movies = Channel(5, "movies")
    send = {"channel": "movies", "text": NOTE, "code": say.code_for(5, NOTE)}

    async def scenario(client, app):
        movies.error = discord.Forbidden(NS(status=403, reason="Forbidden"), {"message": "Missing Access", "code": 1})
        status, body = await ask(client, **send)
        assert status == 409 and "Missing Access" in body["error"]
        movies.error = TimeoutError()  # refused above, so trying again is fine. Now it may have gone through:
        status, body = await ask(client, **send)
        assert status == 502 and "before trying again" in body["error"]
        movies.error = None
        assert (await ask(client, **send))[0] == 409 and movies.sent == []

    run(scenario, bot_with(movies))


def test_text_limits():
    assert say.clean("  a\r\nb \n") == "a\nb"
    assert say.clean("x" * 2000)
    for bad in ("", "  \n", "x" * 2001, "🍿" * 1001):
        with pytest.raises(say.SayError):
            say.clean(bad)


def test_finding_a_channel():
    a, b, c = Channel(1, "polls"), Channel(2, "🏠-office"), Channel(3, "🎬-office")
    assert say.find_channel([a, b], "#Polls") is a
    assert say.find_channel([a, b], "2") is b
    assert say.find_channel([a, b], "office") is b
    assert say.find_channel([a, b, c], "🎬-office") is c
    with pytest.raises(say.SayError, match="More than one"):
        say.find_channel([a, b, c], "office")
    with pytest.raises(say.SayError, match="#polls"):
        say.find_channel([a], "poll")
    with pytest.raises(say.SayError):
        say.find_channel([a], "")


def test_channels_pingwin_cant_post_in_are_left_out():
    async def scenario(client, app):
        status, body = await ask(client, channel="secret", text=NOTE)
        assert status == 400 and "It can post in: #movies" in body["error"]

    run(scenario, bot_with(Channel(5, "movies"), Channel(6, "secret", can_post=False)))


def test_the_command(tmp_path, monkeypatch, capsys):
    """The real command against a real (local) dashboard: look, then post."""
    movies = Channel(5, "movies")
    note = tmp_path / "note.txt"
    note.write_text(NOTE + "\n", encoding="utf-8-sig")  # as Windows PowerShell saves it
    url_file = tmp_path / "url"
    monkeypatch.setattr(server, "URL_FILE", url_file)
    base = ["--channel", "movies", "--file", str(note)]
    assert say.main(base) == 1 and "Start Pingwin first" in capsys.readouterr().err

    async def scenario(client, app):
        url_file.write_text(f"http://127.0.0.1:{client.port}/login?key={KEY}\n", encoding="utf-8")
        assert await asyncio.to_thread(say.main, base) == 0
        out = capsys.readouterr().out
        assert "NOT POSTED YET" in out and NOTE in out and KEY not in out and movies.sent == []
        code = out.rsplit("--send ", 1)[1].strip()
        assert await asyncio.to_thread(say.main, [*base, "--send", ""]) == 1 and movies.sent == []
        assert await asyncio.to_thread(say.main, [*base, "--send", code]) == 0
        assert "Posted in #movies: https://" in capsys.readouterr().out
        assert [t for t, _ in movies.sent] == [NOTE]
        url_file.write_text(f"http://evil.example:{client.port}/login?key={KEY}\n", encoding="utf-8")
        assert await asyncio.to_thread(say.main, base) == 1  # the key only ever goes to this PC

    run(scenario, bot_with(movies))
