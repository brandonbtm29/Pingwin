"""Post a message as Pingwin, from the PC it's running on:

    python -m pingwin.say --channel movies --file note.txt                 shows it, posts nothing
    python -m pingwin.say --channel movies --file note.txt --send CODE     posts exactly what was shown

It asks the running Pingwin to do it through the dashboard on this PC (POST /api/say), so it never needs the
bot token. Every message goes out with pings off. The code comes from the first command and only fits that text
in that channel, so what gets posted is what somebody looked at.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

MAX_LENGTH = 2000  # Discord's limit for a bot's message
MENTIONS = re.compile(r"@everyone|@here|<@[!&]?\d+>")


class SayError(Exception):
    pass


# ------------------------------------------------------- shared with the dashboard
def clean(text: str) -> str:
    """The text as it will be posted. Too long is an error: cutting it would post something nobody approved."""
    text = text.replace("\r\n", "\n").strip()
    if not text:
        raise SayError("The message is empty.")
    length = len(text.encode("utf-16-le")) // 2  # counted the careful way: an emoji can be 2
    if length > MAX_LENGTH:
        raise SayError(f"The message is {length} characters. Discord allows {MAX_LENGTH}.")
    return text


def code_for(channel_id: int, text: str) -> str:
    """A short code for this text in this channel."""
    return hashlib.sha256(f"{channel_id}\n{text}".encode()).hexdigest()[:10]


def find_channel(channels: list[Any], wanted: str) -> Any:
    """A channel by ID or name. A name may leave out what's in front of the words (an emoji, say), as long as
    only one channel fits."""

    def plain(name: str) -> str:
        return re.sub(r"^[\W_]+", "", name.casefold())

    wanted = wanted.strip().removeprefix("#")
    if wanted.isdigit() and (found := [c for c in channels if c.id == int(wanted)]):
        return found[0]
    found = [c for c in channels if c.name.casefold() == wanted.casefold()]
    if not found and plain(wanted):
        found = [c for c in channels if plain(c.name) == plain(wanted)]
    if len(found) == 1:
        return found[0]
    if found:
        raise SayError(f"More than one channel is called {wanted}. Use its ID instead.")
    names = ", ".join(f"#{c.name}" for c in channels) or "none"
    raise SayError(f"Pingwin can't post in a channel called {wanted!r}. It can post in: {names}")


# ------------------------------------------------------- the command
def ask(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Send a request to the dashboard on this PC. `url` is the sign-in link it writes when it starts."""
    from .dashboard.server import COOKIE, LOCAL_HOSTS

    parts = urlsplit(url)
    key = parse_qs(parts.query).get("key", [""])[0]
    if parts.hostname not in LOCAL_HOSTS or not key:
        raise SayError("Pingwin's dashboard address on this PC doesn't look right. Restart Pingwin.")
    request = urllib.request.Request(
        f"{parts.scheme}://{parts.netloc}/api/say",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Cookie": f"{COOKIE}={key}", "X-Pingwin": "1"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # this PC only, never through a proxy
    try:
        with opener.open(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise SayError("The Pingwin that's running is too old for this. Restart it to update.") from None
        try:
            raise SayError(str(json.load(e)["error"])) from None
        except (ValueError, KeyError, TypeError):
            raise SayError(f"Pingwin's dashboard answered with error {e.code}.") from None
    except urllib.error.URLError as e:  # never connected
        raise SayError(f"Couldn't reach Pingwin on this PC. Is it running? ({e.reason})") from None
    except (OSError, ValueError):  # connected, then no usable answer
        raise SayError("Pingwin didn't answer. If you were posting, look in the channel before trying again.") from None


def main(argv: list[str] | None = None) -> int:
    from .dashboard.server import URL_FILE

    parser = argparse.ArgumentParser(
        prog="python -m pingwin.say",
        description="Post a message as Pingwin. Without --send it only shows what would be posted.",
    )
    parser.add_argument("--channel", required=True, help="the channel's name or ID")
    parser.add_argument("--file", required=True, type=Path, help="a text file (UTF-8) with the message")
    parser.add_argument("--send", metavar="CODE", help="post it, with the code shown the first time")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # a Windows console may not be UTF-8, and messages have emoji
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        try:
            text = clean(args.file.read_text(encoding="utf-8-sig"))
        except OSError as e:
            raise SayError(f"Couldn't read {args.file}: {e.strerror}") from None
        except UnicodeDecodeError:
            raise SayError(f"{args.file} isn't UTF-8 text.") from None
        try:
            url = URL_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            raise SayError("Pingwin's dashboard hasn't run on this PC yet. Start Pingwin first.") from None
        payload = {"channel": args.channel, "text": text}
        if args.send is not None:
            payload["code"] = args.send
        answer = ask(url, payload)
    except SayError as e:
        print(e, file=sys.stderr)
        return 1
    if args.send is not None:
        print(f"Posted in #{answer['channel']}: {answer['url']}")
        return 0
    print(f"NOT POSTED YET. This would go in #{answer['channel']}, pinging nobody:\n\n{answer['text']}\n")
    if answer["mentions"]:
        print(f"These show up in the message but won't notify anyone: {', '.join(answer['mentions'])}")
    print(f"To post exactly this, run the same command with: --send {answer['code']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
