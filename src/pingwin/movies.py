"""The movie library: every movie night watched, everyone's ratings, and movie details.

Stored in the shared settings folder (state/movielib.json):

    movies   {movie_id: {title, year, runtime, imdb_id, imdb_rating, director, writer, stars, genre, poster, plot}}
    history  [{id, movie_id, date, series, ratings: {key: {...}}, prompt, closed, source}]
    pending  {request_id: {...}}   changes waiting for a mod (see cogs/movienight/changes.py)

Movie details come from OMDb (omdbapi.com) and are looked up once, then kept. History can be imported
from a spreadsheet (CSV) and a ratings document (plain text) like the ones many movie clubs keep.
"""

from __future__ import annotations

import csv
import difflib
import io
import logging
import re
import secrets
import time
from datetime import date, datetime
from typing import Any

import aiohttp

from . import store

log = logging.getLogger("pingwin.movies")
STATE = "movielib"
OMDB = "https://www.omdbapi.com/"
SECRET = "OMDB_API_KEY"


# --------------------------------------------------------------------- basics
def load() -> dict[str, Any]:
    lib = store.load(STATE)
    lib.setdefault("movies", {})
    lib.setdefault("history", [])
    lib.setdefault("pending", {})
    lib.setdefault("people", {})  # rater key -> the name they count as (set by a mod on the movie pages)
    return lib


def save(lib: dict[str, Any]) -> None:
    store.snapshot(STATE, keep=1)  # one backup copy, refreshed before the day's first change (state/backups)
    store.save(STATE, lib)


def _cell(text: Any) -> str:
    """Spreadsheet text that can't run as a formula: a leading = + - @ (or tab, carriage return) gets a '."""
    text = "" if text is None else str(text)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def reviews_csv(lib: dict[str, Any], names: dict[str, str]) -> str:
    """Every rating as a spreadsheet: a plain record of the reviews that opens anywhere."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(
        [
            "Date",
            "Movie",
            "Year",
            "Event",
            "Person",
            "Written as",
            "Score",
            "Comment",
            "Question they answered",
            "Asked by",
            "Their answer",
            "Question they asked",
            "Asked to",
            "IMDb",
        ]
    )
    for e in lib["history"]:
        m = lib["movies"].get(e["movie_id"], {})
        ratings = e.get("ratings", {})
        chain = question_chain(e, names)
        for k, r in sorted(ratings.items(), key=lambda kv: kv[1].get("at", 0)):
            w.writerow(
                [
                    e.get("date") or "",
                    _cell(m.get("title", "?")),
                    m.get("year") or "",
                    _cell(e.get("series") or ""),
                    _cell(names.get(k) or r.get("name") or ""),
                    _cell(r.get("name") or ""),
                    "" if r.get("score") is None else f"{r['score']:g}",
                    _cell(r.get("comment") or ""),
                    _cell(r.get("answered") or ""),
                    _cell(chain[k]["from"] or ""),
                    _cell(r.get("answer") or ""),
                    _cell(r.get("ask") or ""),
                    _cell(" & ".join(chain[k]["to"])),
                    f"https://www.imdb.com/title/{m['imdb_id']}/" if m.get("imdb_id") else "",
                ]
            )
    return out.getvalue()


def norm(title: str) -> str:
    """Loose key for matching titles: 'The Thing', 'the thing!' and 'Thing, The' all match."""
    t = title.casefold().strip()
    t = re.sub(r",\s*the$", "", t)
    t = re.sub(r"^(the|a|an)\s+", "", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def movie_id(title: str, year: int | str | None) -> str:
    y = str(year or "").strip()
    return f"{norm(title)}-{y}" if y else norm(title)


def find_movie(lib: dict[str, Any], title: str, year: int | str | None = None) -> dict[str, Any] | None:
    if year:
        m = lib["movies"].get(movie_id(title, year))
        if m:
            return m
    key = norm(title)
    matches = [m for m in lib["movies"].values() if norm(m["title"]) == key]
    if year:
        matches = [m for m in matches if str(m.get("year") or "") == str(year)] or matches
    return matches[0] if len(matches) >= 1 else None


def upsert_movie(lib: dict[str, Any], info: dict[str, Any]) -> dict[str, Any]:
    mid = movie_id(info["title"], info.get("year"))
    cur = lib["movies"].setdefault(mid, {"id": mid, "title": info["title"]})
    for k, v in info.items():
        if v not in (None, "", "N/A", "Not Found") and (cur.get(k) in (None, "") or k in ("title",)):
            cur[k] = v
    cur["id"] = mid
    return cur


def label(m: dict[str, Any]) -> str:
    return f"{m['title']} ({m['year']})" if m.get("year") else m["title"]


# --------------------------------------------------------------------- OMDb
def _num(v: Any) -> float | None:
    try:
        return float(str(v).split()[0].replace(",", ""))
    except (ValueError, IndexError):
        return None


def from_omdb(d: dict[str, Any]) -> dict[str, Any]:
    year = re.match(r"\d{4}", d.get("Year", "") or "")
    runtime = _num(d.get("Runtime"))
    return {
        "title": d.get("Title", ""),
        "year": int(year[0]) if year else None,
        "runtime": int(runtime) if runtime else None,
        "imdb_id": d.get("imdbID"),
        "imdb_rating": _num(d.get("imdbRating")),
        "director": None if d.get("Director") in (None, "N/A") else d["Director"],
        "writer": None if d.get("Writer") in (None, "N/A") else d["Writer"],
        "stars": None if d.get("Actors") in (None, "N/A") else d["Actors"],
        "genre": None if d.get("Genre") in (None, "N/A") else d["Genre"],
        "poster": None if d.get("Poster") in (None, "N/A") else d["Poster"],
        "plot": None if d.get("Plot") in (None, "N/A") else d["Plot"],
        "looked_up": time.time(),
    }


class OmdbLimit(Exception):
    """OMDb's daily request limit is used up."""


class OmdbKeyError(ValueError):
    """OMDb didn't accept the API key (wrong, or not activated from the email yet)."""


async def omdb_lookup(
    http: aiohttp.ClientSession,
    key: str,
    title: str,
    year: int | str | None = None,
    spent: list[int] | None = None,
    imdb_id: str | None = None,
) -> dict[str, Any] | None:
    """Look a movie up on OMDb: by IMDb ID if we have one, else the exact title, then a search for the
    closest match. None if not found.

    `spent` counts the requests made (up to three), for the daily budget."""
    spent = spent if spent is not None else [0]

    async def ask(params: dict[str, str]) -> dict[str, Any]:
        return await _omdb_get(http, key, params, spent)

    if imdb_id and IMDB_ID.fullmatch(imdb_id):
        d = await ask({"i": imdb_id})
        if d.get("Response") == "True":
            return from_omdb(d)
    if not title.strip():
        return None
    y = {"y": str(year)} if year else {}
    d = await ask({"t": title, "type": "movie", **y})
    if d.get("Response") == "True":
        return from_omdb(d)
    hits = (await ask({"s": title, "type": "movie", **y})).get("Search") or []
    if not hits and year:
        # OMDb's year can be a year off ours (festival vs release), so search without it and keep a close one.
        near = []
        for h in (await ask({"s": title, "type": "movie"})).get("Search") or []:
            m = re.match(r"\d{4}", h.get("Year", "") or "")
            if m and abs(int(m[0]) - int(year)) <= 1:
                near.append(h)
        hits = near
    if not hits:
        return None
    d = await ask({"i": hits[0]["imdbID"]})
    return from_omdb(d) if d.get("Response") == "True" else None


def imdb_id_in(text: str) -> str | None:
    """An IMDb ID from a pasted link or ID ('https://www.imdb.com/title/tt0091064/' -> 'tt0091064')."""
    m = IMDB_ID.search(text or "")
    return m[0] if m else None


def set_match(m: dict[str, Any], info: dict[str, Any]) -> None:
    """Point a library movie at the IMDb entry someone picked, replacing details from a wrong match."""
    for k, v in info.items():
        if k in ("title", "id", "year") or v in (None, "", "N/A"):
            continue  # keep our title and year (OMDb's year is sometimes the US release)
        m[k] = v
    if not m.get("year") and info.get("year"):
        m["year"] = info["year"]
    m.pop("omdb_tries", None)
    m.pop("omdb_at", None)
    m["matched_by_hand"] = True


def unmatched(lib: dict[str, Any], watch: dict[str, Any]) -> list[dict[str, Any]]:
    """Movies with no IMDb entry yet that OMDb couldn't find: watched ones first, then watchlist movies."""
    watched = {e["movie_id"]: e.get("date") for e in lib["history"]}
    out = []
    for m in lib["movies"].values():
        if m.get("imdb_id") or m.get("omdb_tries", 0) == 0:
            continue
        out.append(
            {
                "kind": "movie",
                "id": m["id"],
                "title": m["title"],
                "year": m.get("year"),
                "tries": m.get("omdb_tries", 0),
                "watched": watched.get(m["id"]),
            }
        )
    for key, data in watch.items():
        if not isinstance(data, dict):
            continue
        for n in data.get("nominations", []):
            if n.get("watched") or (n.get("movie_id") and n["movie_id"] in lib["movies"]) or not n.get("omdb_tries"):
                continue
            out.append(
                {
                    "kind": "nom",
                    "id": n["id"],
                    "series_key": key,
                    "title": n["title"],
                    "year": n.get("year"),
                    "tries": n.get("omdb_tries", 0),
                    "watched": None,
                }
            )
    out.sort(key=lambda x: (x["watched"] is None, -(int((x["watched"] or "0").replace("-", "") or 0))))
    return out


def retry_unmatched(lib: dict[str, Any], watch: dict[str, Any]) -> int:
    """Let the background filler look everything that wasn't found up again (with the newer search)."""
    n = 0
    for m in lib["movies"].values():
        if not m.get("imdb_id") and m.get("omdb_tries"):
            m.pop("omdb_tries", None)
            m.pop("omdb_at", None)
            m.pop("looked_up", None)
            n += 1
    for data in watch.values():
        if isinstance(data, dict):
            for x in data.get("nominations", []):
                if x.get("omdb_tries") and not x.get("watched"):
                    x.pop("omdb_tries", None)
                    x.pop("omdb_at", None)
                    n += 1
    return n


IMDB_ID = re.compile(r"tt\d{6,10}")


async def _omdb_get(http: aiohttp.ClientSession, key: str, params: dict[str, str], spent: list[int]) -> dict[str, Any]:
    spent[0] += 1
    async with http.get(OMDB, params={"apikey": key, **params}) as r:
        d = await r.json(content_type=None)
    err = str(d.get("Error", ""))
    if "limit" in err.lower():
        raise OmdbLimit(err)
    if "api key" in err.lower():
        raise OmdbKeyError(err or "OMDb didn't accept the API key")
    return d


async def omdb_search(
    http: aiohttp.ClientSession, key: str, query: str, year: int | str | None = None, spent: list[int] | None = None
) -> list[dict[str, Any]]:
    """Movies whose titles match what someone is typing (one OMDb request, up to 10 results)."""
    spent = spent if spent is not None else [0]
    params = {"s": query.strip(), "type": "movie", **({"y": str(year)} if year else {})}
    d = await _omdb_get(http, key, params, spent)
    out = []
    for hit in d.get("Search") or []:
        y = re.match(r"\d{4}", hit.get("Year", "") or "")
        out.append(
            {
                "title": hit.get("Title", ""),
                "year": int(y[0]) if y else None,
                "imdb_id": hit.get("imdbID"),
                "poster": None if hit.get("Poster") in (None, "", "N/A") else hit["Poster"],
            }
        )
    return [h for h in out if h["title"]]


def search_library(lib: dict[str, Any], query: str, limit: int = 6) -> list[dict[str, Any]]:
    """Movies we already know (watched or listed) whose titles match, best first."""
    q = norm(query)
    if len(q) < 2:
        return []
    watched = {e["movie_id"] for e in lib["history"]}
    hits = []
    for m in lib["movies"].values():
        t = norm(m.get("title", ""))
        if q in t:
            hits.append((0 if t.startswith(q) else 1, -(m.get("year") or 0), m))
    hits.sort(key=lambda h: (h[0], h[1]))
    return [
        {
            "title": m["title"],
            "year": m.get("year"),
            "imdb_id": m.get("imdb_id"),
            "poster": m.get("poster"),
            "watched": m["id"] in watched,
        }
        for *_, m in hits[:limit]
    ]


RETRY_AFTER = 7 * 86400  # look a missed movie up again after a week, up to MAX_TRIES times
MAX_TRIES = 3


def needs_details(item: dict[str, Any], now: float) -> bool:
    if item.get("looked_up"):
        return False
    tries = item.get("omdb_tries", 0)
    return tries == 0 or (tries < MAX_TRIES and now - item.get("omdb_at", 0) > RETRY_AFTER)


def plausible(m: dict[str, Any], info: dict[str, Any]) -> bool:
    """Is an OMDb result really this movie? (A different year usually means a remake or a namesake.)"""
    if m.get("year") and info.get("year"):
        return abs(int(m["year"]) - int(info["year"])) <= 1
    return True


def merge_details(m: dict[str, Any], info: dict[str, Any]) -> dict[str, Any]:
    """Fill in what a library movie is missing from an OMDb result. Keeps its own title and id, and its
    IMDb ID if it has one (a different one would be another movie; set_match is for fixing a wrong match)."""
    for k, v in info.items():
        if k in ("title", "id") or v in (None, "", "N/A"):
            continue
        if k == "looked_up" or m.get(k) in (None, ""):
            m[k] = v
    if not m.get("year") and info.get("year"):
        m["year"] = info["year"]
    m.pop("omdb_tries", None)
    m.pop("omdb_at", None)
    return m


def note_miss(item: dict[str, Any], now: float) -> None:
    item["omdb_tries"] = item.get("omdb_tries", 0) + 1
    item["omdb_at"] = now


def details_todo(lib: dict[str, Any], watch: dict[str, Any], now: float) -> list[tuple]:
    """What still needs OMDb details: watched movies (newest first), other library movies, then
    watchlist movies that aren't in the library yet. ('movie', id, title, year) or ('nom', key, id, title, year)."""
    out: list[tuple] = []
    seen: set[str] = set()
    for e in reversed(lib["history"]):
        m = lib["movies"].get(e["movie_id"])
        if m and m["id"] not in seen and needs_details(m, now):
            seen.add(m["id"])
            out.append(("movie", m["id"], m["title"], m.get("year")))
    for m in lib["movies"].values():
        if m["id"] not in seen and needs_details(m, now):
            seen.add(m["id"])
            out.append(("movie", m["id"], m["title"], m.get("year")))
    for key, data in watch.items():
        if not isinstance(data, dict):
            continue
        for n in data.get("nominations", []):
            if n.get("watched") or (n.get("movie_id") and n["movie_id"] in lib["movies"]):
                continue
            if needs_details(n, now):
                out.append(("nom", key, n["id"], n["title"], n.get("year")))
    return out


def details_progress(lib: dict[str, Any], watch: dict[str, Any]) -> dict[str, int]:
    done = sum(1 for m in lib["movies"].values() if m.get("looked_up"))
    noms = [
        n
        for d in watch.values()
        if isinstance(d, dict)
        for n in d.get("nominations", [])
        if not n.get("watched") and not (n.get("movie_id") and n["movie_id"] in lib["movies"])
    ]
    missed = sum(1 for m in lib["movies"].values() if not m.get("looked_up") and m.get("omdb_tries", 0) >= MAX_TRIES)
    missed += sum(1 for n in noms if n.get("omdb_tries", 0) >= MAX_TRIES)
    total = len(lib["movies"]) + len(noms)
    return {"done": done, "total": total, "not_found": missed, "left": total - done - missed}


# --------------------------------------------------------------------- history
def new_entry(movie: dict[str, Any], day: str | None, series: str, source: str = "pingwin") -> dict[str, Any]:
    return {
        "id": secrets.token_hex(4),
        "movie_id": movie["id"],
        "date": day,
        "series": series,
        "ratings": {},
        "source": source,
        "created": time.time(),
    }


def ratings_avg(entry: dict[str, Any]) -> float | None:
    scores = [r["score"] for r in entry.get("ratings", {}).values() if isinstance(r.get("score"), (int, float))]
    if scores:
        return round(sum(scores) / len(scores), 1)
    return entry.get("group_avg")


def add_rating(
    entry: dict[str, Any],
    key: str,
    *,
    name: str,
    score: float | None,
    comment: str = "",
    user_id: str | None = None,
    answer: str = "",
    ask: str = "",
    answered: str = "",
    answered_from: str | None = None,
    ask_for: str | None = None,
    ask_for_name: str = "",
    by: str | None = None,
    by_name: str = "",
) -> None:
    """Save rater `key`'s rating. `by` is the member who entered it for them (a guest, or someone watching
    with them), when that isn't the rater themselves."""
    entry.setdefault("ratings", {})[key] = {
        "name": name,
        "user_id": user_id,
        "score": score,
        "comment": comment.strip(),
        "answered": answered.strip(),  # the question they were asked by the previous rater
        "answer": answer.strip(),
        "ask": ask.strip(),  # the question they pass on to the next rater
        "answered_from": answered_from if answered else None,  # rater key of whoever asked them
        "ask_for": ask_for if ask.strip() else None,  # the member their question is for (None: whoever's next)
        "ask_for_name": ask_for_name if ask.strip() and ask_for else "",
        "at": time.time(),
    }
    if by and by != key:
        entry["ratings"][key].update(by=by, by_name=by_name)


def guest_name(text: str) -> str:
    """A guest's name as typed, tidied (one line, at most 40 characters). Raises ValueError when it can't be a
    name. Their ratings are saved under 'name:<name>', like ratings imported by name, so People can group them."""
    name = re.sub(r"\s+", " ", str(text or "")).strip()[:40]
    if len(name) < 2 or name.startswith("@"):
        raise ValueError("Type the guest's name.")
    return name


def guest_key(name: str) -> str:
    return f"name:{name.casefold()}"


def entered_for_problem(entry: dict[str, Any], key: str, by: str) -> str:
    """Why member `by` can't enter or change rater `key`'s rating ("" if they can): the rating is someone's own,
    or someone else entered it for them. Mods aren't held to this."""
    r = entry.get("ratings", {}).get(key)
    if not r or key == by or r.get("by") == by:
        return ""
    if r.get("by"):
        return f"{r.get('by_name') or 'someone else'} already entered a rating for them"
    return "they already have a rating for this one; they can change it with Rate it"


def recent_guests(lib: dict[str, Any], names: dict[str, str], limit: int = 24) -> list[tuple[str, str]]:
    """Guests who rated before (by name, not linked to a member under People), newest first: (key, name)."""
    people = lib.get("people", {})
    newest: dict[str, tuple[float, str]] = {}
    for e in lib["history"]:
        for k, r in e.get("ratings", {}).items():
            if k.startswith("name:") and not str(people.get(k) or "").startswith("@"):
                at = float(r.get("at") or 0)
                if k not in newest or at >= newest[k][0]:
                    newest[k] = (at, r.get("name") or k[5:])
    keys = sorted(newest, key=lambda k: -newest[k][0])[:limit]
    return [(k, names.get(k) or newest[k][1]) for k in keys]


DONE_MARKS = ("✅", "✔️", "✔", "☑️", "☑")
TODO_MARKS = ("🇽", "❌", "✖️", "✖", "⬜", "☐", "🔲", "▫️", "◻️")
LIST_PREFIX = re.compile(r"^(?:[-*•·]|\d{1,3}[.)])\s*")


def parse_list_message(text: str) -> list[dict[str, Any]]:
    """Movies from a list message like a pinned watchlist.

    Lines marked ✅ are watched and 🇽 (or ❌, ⬜) are still waiting. If no line has a mark, every
    line counts as waiting, except a title line at the top ending in ':'."""
    rows = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    marked = any(ln.startswith(DONE_MARKS + TODO_MARKS) for ln in lines)
    for ln in lines:
        done = ln.startswith(DONE_MARKS)
        if marked and not (done or ln.startswith(TODO_MARKS)):
            continue  # a heading like 'Movies list part 2'
        for m in DONE_MARKS + TODO_MARKS:
            if ln.startswith(m):
                ln = ln[len(m) :].strip()
                break
        ln = LIST_PREFIX.sub("", ln).strip(" *_~")
        if not ln or (not marked and ln.endswith(":")):
            continue
        year, note = None, ""
        m = re.search(r"\((\d{4})\b([^)]*)\)\s*$", ln)
        if m:
            year, note, ln = int(m[1]), m[2].strip(" ,;-"), ln[: m.start()].strip()
        else:
            m = re.search(r"\s((?:18|19|20)\d\d)$", ln)
            if m and len(ln) > 5:
                year, ln = int(m[1]), ln[: m.start()].strip()
        if ln:
            rows.append({"title": ln[:100], "year": year, "note": note[:80], "done": done})
    return rows


def rater_links(lib: dict[str, Any]) -> dict[str, str]:
    """The Discord member (user ID) behind each rater key, where there is one."""
    links = {}
    for e in lib["history"]:
        for k in e.get("ratings", {}):
            if k.isdigit():
                links[k] = k
    for k, v in lib.get("people", {}).items():
        if isinstance(v, str) and v.startswith("@") and v[1:].isdigit():
            links[k] = v[1:]
    return links


def rater_names(lib: dict[str, Any], members: dict[str, str] | None = None) -> dict[str, str]:
    """Who each rater key is: the member or name a mod set under People, else their current server
    name (Discord ratings), else the newest name they rated under.

    Keys are 'user-id' for Discord ratings and 'name:sam' for ratings imported by name.
    `members` maps user IDs to current display names."""
    members = members or {}
    latest: dict[str, tuple[float, int, str]] = {}
    n = 0
    for e in lib["history"]:
        for k, r in e.get("ratings", {}).items():
            n += 1
            stamp = (r.get("at") or 0, n, r.get("name") or "?")
            if k not in latest or stamp[:2] >= latest[k][:2]:
                latest[k] = stamp
    names = {k: v[2] for k, v in latest.items()}
    for k in names:
        if k.isdigit() and k in members:
            names[k] = members[k]
    for k, v in lib.get("people", {}).items():
        if not v:
            continue
        if v.startswith("@") and v[1:].isdigit():
            uid = v[1:]
            names[k] = members.get(uid) or names.get(uid) or "A former member"
        else:
            names[k] = v
    return names


def set_people(lib: dict[str, Any], mapping: dict[str, Any]) -> int:
    """Save 'counts as' names for rater keys. A blank name goes back to the name as written."""
    people = lib.setdefault("people", {})
    known = {k for e in lib["history"] for k in e.get("ratings", {})}
    changed = 0
    for key, name in mapping.items():
        key = str(key)[:80]
        if key not in known and key not in people:
            continue
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:40]
        if name.startswith("@") and not name[1:].isdigit():
            name = name[1:]  # only '@<user id>' links a member; '@sam' is just a name
        if name and people.get(key) != name:
            people[key] = name
            changed += 1
        elif not name and key in people:
            people.pop(key)
            changed += 1
    return changed


# The question game: each rater can ask a question, either of one member they pick ("ask_for") or of whoever
# rates next. A question is answered once someone's rating says it answered it ("answered_from").
def open_questions(entry: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Questions nobody has answered yet, oldest first: (asker's rater key, their rating)."""
    ratings = entry.get("ratings", {})
    done = {r["answered_from"] for r in ratings.values() if r.get("answered") and r.get("answered_from")}
    return sorted(
        ((k, r) for k, r in ratings.items() if r.get("ask") and k not in done), key=lambda kv: kv[1].get("at", 0)
    )


def question_for(entry: dict[str, Any], key: str | None) -> tuple[str, str | None]:
    """The question rater `key` gets in their rating form, and who asked it: the one they already answered
    (when they change their rating), else one asked of them by name, else the newest one left for whoever
    rates next. ("", None) when there's none."""
    mine = entry.get("ratings", {}).get(key or "") or {}
    if mine.get("answered"):
        return mine["answered"], mine.get("answered_from")
    waiting = [(k, r) for k, r in open_questions(entry) if k != key]
    for k, r in waiting:
        if key and r.get("ask_for") == key:
            return r["ask"], k
    for k, r in reversed(waiting):
        if not r.get("ask_for"):
            return r["ask"], k
    return "", None


def open_question(entry: dict[str, Any]) -> str:
    """The question waiting for whoever rates next (not one asked of someone by name)."""
    return question_for(entry, None)[0]


def ask_problem(entry: dict[str, Any], asker: str, target: str) -> str:
    """Why `asker` can't send their question to member `target` ("" if they can): one question each."""
    if target == asker:
        return "you can't ask yourself"
    theirs = entry.get("ratings", {}).get(target) or {}
    if theirs.get("answered") and theirs.get("answered_from") != asker:
        return "they already answered a question for this movie"
    if any(r.get("ask_for") == target for k, r in open_questions(entry) if k != asker):
        return "someone else's question is already waiting for them"
    return ""


def question_chain(entry: dict[str, Any], names: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Who asked whom, for each rater key: {"from": name, "to": [names]}.

    "from" is whoever asked them the question they answered; "to" is who their own question went to."""
    ratings = entry.get("ratings", {})

    def who(k: str) -> str:
        return names.get(k) or ratings.get(k, {}).get("name") or "Someone"

    out: dict[str, dict[str, Any]] = {k: {"from": None, "to": []} for k in ratings}
    for k, r in ratings.items():
        src = r.get("answered_from")
        if r.get("answered") and src:
            asker = ratings.get(src, {})
            out[k]["from"] = asker.get("asked_by") or who(src)
            if src in out:
                out[src]["to"].append(who(k))
    for k, r in ratings.items():
        if r.get("ask") and not out[k]["to"] and r.get("ask_for"):  # asked of a member who hasn't answered yet
            out[k]["to"] = [names.get(r["ask_for"]) or r.get("ask_for_name") or "someone"]
        elif r.get("ask") and not out[k]["to"] and r.get("ask_to"):
            out[k]["to"] = [r["ask_to"]]  # as written in the document, for someone who didn't rate
    return out


def parse_score(text: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", text or "")
    if not m:
        return None
    v = float(m[0])
    return v if 0 <= v <= 10 else None


# --------------------------------------------------------------------- importing
def _series_key(text: str) -> str:
    """'Movie Mondays', 'movie monday' and 'MOVIE-MONDAY' all give 'moviemonday'."""
    key = re.sub(r"[^a-z0-9]", "", (text or "").casefold())
    return key[:-1] if key.endswith("s") and len(key) > 3 else key


def series_name(session: str, known: list[str], full_names: dict[str, str] | None = None) -> str:
    """Which series a spreadsheet's session column means: its short name ('MMM') or its full name
    ('Movie Mondays', from the series settings). Anything else is kept as written."""
    key = _series_key(session)
    for k in known:
        if key and key in (_series_key(k), _series_key((full_names or {}).get(k, ""))):
            return k
    return session.strip() or "Other"


def _date(text: str) -> str | None:
    text = (text or "").strip()
    for fmt in ("%A, %B %d, %Y", "%B %d, %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _int(text: str) -> int | None:
    v = _num(text)
    return int(v) if v else None


def parse_sheet(csv_text: str) -> list[dict[str, Any]]:
    """Rows from a movie log spreadsheet: Date, Movie, Year, Duration, Session, IMDB rating, our rating, ..."""
    reader = csv.reader(io.StringIO(csv_text))
    rows = list(reader)
    if not rows:
        return []
    head = [h.casefold() for h in rows[0]]

    def col(*words: str) -> int | None:
        for i, h in enumerate(head):
            if all(w in h for w in words):
                return i
        return None

    c = {
        "date": col("date"),
        "title": col("movie") if col("movie") is not None else col("title"),
        "year": col("year"),
        "runtime": col("duration") if col("duration") is not None else col("runtime"),
        "session": col("session") if col("session") is not None else col("series"),
        "imdb": col("imdb"),
        "ours": col("our"),
        "director": col("director"),
        "writer": col("writer"),
        "stars": col("star"),
    }
    out = []
    for r in rows[1:]:

        def get(k: str, r: list[str] = r) -> str:
            i = c.get(k)
            return r[i].strip() if i is not None and i < len(r) else ""

        title = get("title")
        if not title or title.startswith("="):
            continue
        year, runtime = _int(get("year")), _int(get("runtime"))
        if year and runtime and year < 1800 and runtime > 1800:  # columns swapped
            year, runtime = runtime, year
        out.append(
            {
                "date": _date(get("date")),
                "title": title,
                "year": year,
                "runtime": runtime,
                "session": get("session"),
                "imdb_rating": _num(get("imdb")),
                "group_avg": _num(get("ours")),
                "director": get("director") or None,
                "writer": get("writer") or None,
                "stars": get("stars") or None,
            }
        )
    return out


# (No two whitespace runs back to back in these: on a long line of spaces they'd take minutes to fail.)
RATING = re.compile(
    r"^(?P<name>[A-Z][\w .'’&/-]{0,30}?)\s*(?:(?:’s|'s)\s*)?"
    r"\(\s*(?P<score>[\d.]+|NA|N/A|U|)\s*/\s*10(?:\.0)?\s*\)\s*[:\-–]?\s*(?P<comment>.*)$"
)
RATING_ALT = re.compile(r"^(?P<name>[A-Z][\w .'’&/-]{0,30}):\s*(?P<score>[\d.]+)\s*/\s*10\s*(?P<comment>.*)$")
QUESTION = re.compile(r"^To\s*(?P<to>[^:]{0,60}):\s*(?P<q>.*)$", re.I)
FROM_PART = re.compile(r"\s+from\s+", re.I)
NAME_SPLIT = re.compile(r"\s*(?:,|&|\band\b|\+)\s*", re.I)
DATE_LINE = re.compile(r"^Date watched:\s*(?P<date>.+)$", re.I)


def _title_key(line: str) -> str:
    return norm(re.sub(r"\(\d{4}\)|\d+(\.\d+)?\s*$|:\s*remake", "", line, flags=re.I))


BULLET = re.compile(r"^[*•\-–]\s*")
HOW_MANY = re.compile(r"^how many\b|\bout of\b", re.I)
SEPARATOR = re.compile(r"^[_\-=*]{6,}$")
TOC_LINE = re.compile(r"^(?P<title>\S.*?)(?:\t+|\s{2,})(?P<page>\d{1,4})$")


def _people_text(text: str) -> str:
    """'jordan and casey' -> 'Jordan & Casey' (names as written, tidied)."""
    names = [n.strip() for n in NAME_SPLIT.split(text.strip()) if n.strip()]
    return " & ".join(n[:1].upper() + n[1:] for n in names)


MAX_LINE = 4000


def parse_ratings_doc(text: str, titles: set[str] | None = None) -> list[dict[str, Any]]:
    """Sections of a ratings document: a movie title line, 'Date watched: ...', then lines like
    'Name (7/10): comment' and 'To Name: how many X out of Y?' passed to the next person.

    Sections are found by a separator line (________) before them, or by a title followed by
    'Date watched' or a rating. `titles` (normalized movie titles) helps spot the second kind.
    A table of contents at the top ('Title    12') names sections that start without a title."""
    titles = titles or set()
    # A line is a title, a rating or a question: past a few thousand characters it's not worth matching.
    lines = [ln.strip().replace("\u200b", "")[:MAX_LINE] for ln in text.splitlines()]
    sections: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    last_rating: dict[str, Any] | None = None
    toc: list[str] = []
    toc_at = -1  # where the latest section sits in the table of contents
    after_sep = False
    seen_sep = False

    def start(title: str | None) -> dict[str, Any]:
        nonlocal toc_at
        if title is None and 0 <= toc_at + 1 < len(toc):
            title = toc[toc_at + 1]  # an untitled section: the next one in the contents
        if title:
            key = _title_key(title)
            keys = [_title_key(t) for t in toc]
            later = [n for n in range(toc_at + 1, len(toc)) if keys[n] == key]
            if later:
                toc_at = later[0]
            elif title in toc:
                toc_at = toc.index(title)
        sec = {"title": title or "", "date": None, "ratings": []}
        sections.append(sec)
        return sec

    for i, ln in enumerate(lines):
        if not ln:
            continue
        if SEPARATOR.match(ln):
            after_sep = seen_sep = True
            cur, last_rating = None, None
            continue
        is_rating = RATING.match(ln) or RATING_ALT.match(ln)
        if not seen_sep and not sections and len(ln) < 120:
            m = TOC_LINE.match(ln)
            if m and not is_rating:
                toc.append(m["title"].strip())
                continue
        if after_sep:
            after_sep = False
            if is_rating:
                cur = start(None)
                last_rating = None
            elif not DATE_LINE.match(ln) and not QUESTION.match(ln) and len(ln) < 100:
                cur = start(ln)
                last_rating = None
                continue
        nxt = next((x for x in lines[i + 1 : i + 4] if x), "")
        key = _title_key(ln)
        titled = (
            len(ln) < 80 and bool(key) and (key in titles or any(len(k) >= 5 and key.startswith(k) for k in titles))
        )
        if (
            not is_rating
            and not QUESTION.match(ln)
            and not DATE_LINE.match(ln)
            and (DATE_LINE.match(nxt) or (titled and (RATING.match(nxt) or RATING_ALT.match(nxt))))
        ):
            cur = start(ln)
            last_rating = None
            continue
        if cur is None:
            continue
        m = DATE_LINE.match(ln)
        if m:
            cur["date"] = _date(m["date"])
            continue
        m = is_rating
        if m:
            score = None if m["score"] in ("", "NA", "N/A", "U") else _num(m["score"])
            last_rating = {
                "name": m["name"].strip(),
                "score": score,
                "comment": m["comment"].strip(),
                "ask": "",
                "ask_to": "",
                "asked_by": "",
            }
            cur["ratings"].append(last_rating)
            continue
        bare = BULLET.sub("", ln)
        m = QUESTION.match(bare)
        if last_rating is not None and (m or (bare != ln and HOW_MANY.search(bare))):
            q = (m["q"] if m else bare).strip()
            if q:
                last_rating["ask"] = q
                if m:
                    parts = FROM_PART.split(m["to"].strip(), maxsplit=1)  # 'To Morgan from Jordan and Sam'
                    last_rating["ask_to"] = _people_text(parts[0])
                    last_rating["asked_by"] = _people_text(parts[1]) if len(parts) > 1 else ""
            continue
        if (
            last_rating is not None
            and len(last_rating["comment"]) < 2000
            and not ln.lower().startswith(("transcript", "to "))
        ):
            last_rating["comment"] = (last_rating["comment"] + " " + ln).strip()
    return [s for s in sections if s["ratings"] and s["title"] and s["title"].casefold() != "template"]


def match_name(name: str, members: dict[str, str], prefer: set[str] | frozenset[str] = frozenset()) -> str | None:
    """Find a member ID for a first name like 'Sam' among {user_id: 'Sammy (Sam) sam_the_great'}.

    When the name fits more than one member (someone with a second account, two Sams), the one in `prefer`
    (members who already have ratings) wins; if that doesn't settle it, nobody does, so the rating is kept by
    name instead of landing on whichever account Discord happened to list first."""
    key = name.casefold().strip()
    if len(key) < 3:
        return None
    found = []
    for uid, names in members.items():
        words = re.findall(r"[a-z0-9]+", names.casefold())
        if key in words or any(w.startswith(key) for w in words if len(key) >= 4):
            found.append(uid)
    if len(found) > 1:
        found = [uid for uid in found if uid in prefer]
    return found[0] if len(found) == 1 else None


def same_imported_rating(entry: dict[str, Any], r: dict[str, Any]) -> str | None:
    """The key of a rating already imported into this movie night from the same line of the document (same
    name, score and comment), whatever key it was filed under. Stops a re-import adding a second copy."""
    for key, old in entry.get("ratings", {}).items():
        if (
            old.get("at", 1) == 0
            and (old.get("name") or "").casefold() == r["name"].casefold()
            and old.get("score") == r["score"]
            and (old.get("comment") or "") == r["comment"].strip()
        ):
            return key
    return None


def _close(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if len(min(a, b, key=len)) >= 8 and (a.startswith(b) or b.startswith(a)):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def _names_in(text: str) -> list[str]:
    return [n.casefold() for n in NAME_SPLIT.split(text or "") if len(n.strip()) >= 2]


def _question_links(
    rows: list[tuple[str, str | None, dict[str, Any]]], members: dict[str, str]
) -> dict[str, tuple[str, str]]:
    """{rater key: (asker key, question)} for one document section.

    'To Jordan: ...' under Sam's rating goes to Jordan (whoever rated as Jordan or matches her);
    a question without a 'To' goes to the next person who rated."""
    out: dict[str, tuple[str, str]] = {}
    for i, (key, _uid, r) in enumerate(rows):
        q = r.get("ask", "")
        if not q:
            continue
        targets = []
        for name in _names_in(r.get("ask_to", "")):
            uid = match_name(name, members)
            hit = next(
                (
                    k
                    for k, u, x in rows[i + 1 :] + rows[:i]
                    if (uid and u == uid)
                    or x["name"].casefold() == name
                    or (len(name) >= 3 and x["name"].casefold().startswith(name))
                    or (len(x["name"]) >= 3 and name.startswith(x["name"].casefold()))
                ),
                None,
            )
            if hit and hit != key:
                targets.append(hit)
        if not targets and not r.get("ask_to") and i + 1 < len(rows):
            targets = [rows[i + 1][0]]
        for t in targets:
            out.setdefault(t, (key, q))
    return out


def import_history(
    lib: dict[str, Any],
    sheet: list[dict[str, Any]],
    doc: list[dict[str, Any]],
    known_series: list[str],
    members: dict[str, str] | None = None,
    full_names: dict[str, str] | None = None,
) -> dict[str, int]:
    """Merge a spreadsheet log and a ratings document into the library. Safe to run again.

    `full_names` maps each series' short name to its full name, to recognise either in the sheet."""
    members = members or {}
    stats = {"movies": 0, "entries": 0, "ratings": 0, "skipped": 0}
    raters = {k for e in lib["history"] for k in e.get("ratings", {}) if k.isdigit()}
    existing = {(e.get("date"), e["movie_id"]) for e in lib["history"]}
    by_movie_date: dict[tuple[str | None, str], dict[str, Any]] = {
        (e.get("date"), e["movie_id"]): e for e in lib["history"]
    }
    for row in sheet:
        before = len(lib["movies"])
        m = upsert_movie(
            lib, {k: row[k] for k in ("title", "year", "runtime", "imdb_rating", "director", "writer", "stars")}
        )
        stats["movies"] += len(lib["movies"]) - before
        key = (row["date"], m["id"])
        if key in existing:
            stats["skipped"] += 1
            continue
        e = new_entry(m, row["date"], series_name(row["session"], known_series, full_names), source="import")
        if row.get("group_avg") is not None:
            e["group_avg"] = row["group_avg"]
        lib["history"].append(e)
        existing.add(key)
        by_movie_date[key] = e
        stats["entries"] += 1
    # Ratings: match each document section to a history entry by date, then by title.
    for sec in doc:
        entry = None
        if sec["date"]:
            same_day = [e for e in lib["history"] if e.get("date") == sec["date"]]
            entry = next(
                (
                    e
                    for e in same_day
                    if norm(lib["movies"][e["movie_id"]]["title"]) in norm(sec["title"])
                    or norm(sec["title"]) in norm(lib["movies"][e["movie_id"]]["title"])
                ),
                None,
            )
            entry = entry or (same_day[0] if len(same_day) == 1 else None)
        if entry is None:
            t = re.sub(r"\(\d{4}\)|\d+(\.\d+)?\s*$|:\s*remake", "", sec["title"], flags=re.I).strip()
            year = re.search(r"\((\d{4})\)", sec["title"])
            cands = [e for e in lib["history"] if norm(lib["movies"][e["movie_id"]]["title"]) == norm(t)]
            if year:
                cands = [e for e in cands if str(lib["movies"][e["movie_id"]].get("year")) == year[1]] or cands
                if not cands:  # same year, nearly the same title ('Birdemic' / 'Birdemic: Shock and Terror')
                    cands = [
                        e
                        for e in lib["history"]
                        if str(lib["movies"][e["movie_id"]].get("year")) == year[1]
                        and _close(norm(lib["movies"][e["movie_id"]]["title"]), norm(t))
                    ]
            entry = cands[0] if len(cands) == 1 else None
        if entry is None:
            stats["skipped"] += 1
            continue
        rows = []
        for r in sec["ratings"]:
            key = same_imported_rating(entry, r)  # imported before: keep it where it is
            if key:
                uid = key if key.isdigit() else None
            else:
                uid = match_name(r["name"], members, raters)
                key = uid or f"name:{r['name'].casefold()}"
            rows.append((key, uid, r))
        links = _question_links(rows, members)
        for key, uid, r in rows:
            asker, question = links.get(key, (None, ""))
            old = entry["ratings"].get(key)
            if old is not None:  # already imported: fill in who asked whom, keep everything else
                for f, v in (("ask_to", r.get("ask_to", "")), ("asked_by", r.get("asked_by", ""))):
                    if v and not old.get(f):
                        old[f] = v
                if old.get("at", 0) == 0 and "answered_from" not in old:  # imported before questions were linked
                    old["answered_from"] = asker
                    old["answered"] = question
                continue
            add_rating(
                entry,
                key,
                name=r["name"],
                score=r["score"],
                comment=r["comment"],
                user_id=uid,
                ask=r.get("ask", ""),
                answered=question,
                answered_from=asker,
            )
            entry["ratings"][key].update(
                {"at": 0, "ask_to": r.get("ask_to", ""), "asked_by": r.get("asked_by", "")}
            )  # imported: keep document order stable
            stats["ratings"] += 1
    lib["history"].sort(key=lambda e: (e.get("date") or "9999", e.get("created", 0)))
    return stats


def summary(lib: dict[str, Any]) -> dict[str, Any]:
    days = [e["date"] for e in lib["history"] if e.get("date")]
    return {
        "movies": len(lib["movies"]),
        "nights": len(lib["history"]),
        "since": min(days) if days else None,
        "today": date.today().isoformat(),
    }
