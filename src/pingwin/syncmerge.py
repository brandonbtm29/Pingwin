"""Sort out SyncThing's conflict copies of Pingwin's own state files, when Pingwin can be sure how.

SyncThing makes `name.sync-conflict-<date>-<time>-<device>.json` when two PCs change a file before they've
synced. For Pingwin that's a handover: the backup answered for a few minutes while the main PC restarted, often
starting from an old copy it hadn't finished syncing. The PC that's answering merges in what the other copy adds:

* Records with an ID (nominations, polls, nights, night cards, attendance sessions) that only the other copy
  has, if they're newer than the newest record both copies share. Older ones were deleted or tidied away here,
  and the other copy only has them because it's out of date, so they stay gone.
* Ballots in a poll that's still open, ratings (the newer one wins), and time counted in voice.
* Things that only go one way: a poll that ended, a night card someone decided, Frumples that were paid or
  taken back. A payment is never forgotten, so nobody gets paid twice.

Everything else keeps this PC's version. If the other copy differs anywhere these rules don't cover (or the file
has no rules, or is a settings file like config.toml), Pingwin leaves the conflict on the dashboard for a person
and says why. Copies it sorted out are kept in state/backups/conflicts for a while, in case.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from . import store

log = logging.getLogger(__name__)

CONFLICT = re.compile(r"\.sync-conflict-(?P<date>\d{8})-(?P<time>\d{6})-(?P<device>[A-Z0-9]{7})")
KEEP = 30  # sorted-out copies kept in state/backups/conflicts

# Why the conflicts Pingwin left for a person were left, by path relative to the settings folder.
waiting: dict[str, str] = {}
_logged: dict[str, str] = {}


def _when(value: Any) -> float:
    """A record's time as a Unix timestamp: floats as they are, ISO dates and times parsed; 0 if unknown."""
    if isinstance(value, bool) or value is None:
        return 0.0
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str) and value:
        try:
            t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return 0.0
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        return t.timestamp()
    return 0.0


class Merge:
    """One file's merge: what came from the other copy, and anything it couldn't be sure about."""

    def __init__(self) -> None:
        self.added: list[str] = []
        self.unsure: list[str] = []
        self.cutoff = 0.0  # the newest record both copies share: only the other copy's newer ones are added
        self._shared: list[float] = []
        self._only_here = self._only_there = False

    # ----- records with IDs --------------------------------------------------------------------
    def note_shared(self, cur: dict[str, dict], other: dict[str, dict], when: Callable[[dict], float]) -> None:
        self._shared += [when(cur[k]) for k in cur.keys() & other.keys()]
        self._only_here |= bool(cur.keys() - other.keys())
        self._only_there |= bool(other.keys() - cur.keys())

    def settle_cutoff(self) -> None:
        """The newest record both copies share was there before they went their own ways, so anything only the
        other copy has that's older than it was taken out here. (Rarely, the newest thing they shared is the one
        taken out here; then a little more than the other PC's own work can come back.)"""
        self.cutoff = max(self._shared, default=0.0)
        if not self._shared and self._only_here and self._only_there:
            self.unsure.append("the two copies have nothing in common to go by")

    def records(
        self,
        what: str,
        cur: dict[str, dict],
        other: dict[str, dict],
        when: Callable[[dict], float],
        both: Callable[[dict, dict], dict] | None = None,
        keep_old: Callable[[dict], bool] | None = None,
    ) -> dict[str, dict]:
        """cur with the other copy's newer records added, and `both` applied to the ones they share."""
        out = dict(cur)
        for k, rec in other.items():
            if k in cur:
                if both is not None and rec != cur[k]:
                    out[k] = both(cur[k], rec)
            elif when(rec) > self.cutoff or (keep_old is not None and keep_old(rec)):
                out[k] = copy.deepcopy(rec)
                self.added.append(f"{what} {k}")
        return out

    def same_or_unsure(self, where: str, cur: Any, other: Any) -> Any:
        if cur != other:
            self.unsure.append(f"{where} is different in the other copy")
        return cur


def _fill(cur: dict, other: dict) -> dict:
    """cur, plus any fields only the other copy has (like a nomination it marked watched)."""
    out = dict(cur)
    for k, v in other.items():
        out.setdefault(k, copy.deepcopy(v))
    return out


def _by(items: list[dict], key: str) -> dict[str, dict]:
    return {str(x[key]): x for x in items if isinstance(x, dict) and key in x}


def _as_list(items: list[dict], merged: dict[str, dict], key: str) -> list[dict]:
    """The merged records in cur's order, with the added ones after."""
    seen = {str(x.get(key)) for x in items if isinstance(x, dict)}
    out = [merged[str(x[key])] for x in items if isinstance(x, dict) and str(x.get(key)) in merged]
    out += [r for k, r in merged.items() if k not in seen]
    out += [x for x in items if not (isinstance(x, dict) and key in x)]  # anything without an ID stays as it was
    return out


# --------------------------------------------------------------------- movienight.json
def _poll(cur: dict, other: dict) -> dict:
    if cur.get("status") == "open" and other.get("status") == "done":
        out = _fill(copy.deepcopy(other), cur)  # the other PC ended it and posted the result: don't post it again
    else:
        out = _fill(cur, other)
    if cur.get("status") == "open":  # votes cast on the other PC count while the poll is open here
        ballots = dict(cur.get("ballots") or {})
        for uid, b in (other.get("ballots") or {}).items():
            ballots.setdefault(uid, copy.deepcopy(b))
        out["ballots"] = ballots
    if other.get("end_sent"):
        out["end_sent"] = True
    if other.get("ends_before_hold") and not cur.get("ends_before_hold"):
        out["ends"] = other.get("ends")  # kept open a week longer there, for a held movie
    return out


QUEUE_DATES = ("logged_for", "announced_for", "started")


def _series(m: Merge, name: str, cur: dict, other: dict) -> dict:
    out = dict(cur)
    for key in sorted(set(cur) | set(other)):
        c, o = cur.get(key), other.get(key)
        if key == "nominations":
            merged = m.records(f"{name} nomination", _by(c or [], "id"), _by(o or [], "id"), _nom_when, _fill)
            out[key] = _as_list(c or [], merged, "id")
        elif key == "polls":
            merged = m.records(f"{name} poll", _by(c or [], "pid"), _by(o or [], "pid"), _poll_when, _poll)
            out[key] = _as_list(c or [], merged, "pid")
        elif key == "auto_poll":  # the day the last automatic poll went out: the later one, so it isn't sent twice
            out[key] = max(c or "", o or "") or c
        elif key == "queue" and c != o:
            if not (isinstance(c, dict) and isinstance(o, dict)):
                m.unsure.append(f"{name}'s queue is different in the other copy")
                continue
            newer = any(str(o.get(d) or "") > str(c.get(d) or "") for d in QUEUE_DATES)
            older = any(str(o.get(d) or "") < str(c.get(d) or "") for d in QUEUE_DATES)
            if newer or not older:  # the other PC moved the queue on, or it was changed and we can't tell where
                m.unsure.append(f"{name}'s queue is different in the other copy")
        elif key == "breaks" and c != o:
            today = date.today().isoformat()
            new = [b for b in o or [] if b not in (c or []) and str(b.get("until") or "9999") >= today]
            if new:
                m.unsure.append(f"{name} has a week off in the other copy that isn't here")
        elif key == "held":  # a movie kept for the next showing: the later hold, and what became of it
            out[key] = copy.deepcopy(max(c or {}, o or {}, key=_held_when)) or c
        elif key not in ("nominations", "polls", "auto_poll", "queue", "breaks"):
            m.same_or_unsure(f"{name} {key}", c, o)
    return out


def _held_when(h: dict) -> tuple[float, bool]:
    return _when(h.get("at")), h.get("status") != "waiting"


def _nom_when(n: dict) -> float:
    return _when(n.get("added"))


def _poll_when(p: dict) -> float:
    return _when(p.get("created"))


def _is_series(v: Any) -> bool:
    return isinstance(v, dict) and bool({"nominations", "polls", "queue"} & set(v))


def merge_movienight(cur: dict, other: dict) -> tuple[dict, Merge]:
    m = Merge()
    for name in set(cur) & set(other):
        if _is_series(cur[name]) and _is_series(other[name]):
            c, o = cur[name], other[name]
            m.note_shared(_by(c.get("nominations") or [], "id"), _by(o.get("nominations") or [], "id"), _nom_when)
            m.note_shared(_by(c.get("polls") or [], "pid"), _by(o.get("polls") or [], "pid"), _poll_when)
    m.settle_cutoff()
    out = dict(cur)
    for name in sorted(set(cur) | set(other)):
        c, o = cur.get(name), other.get(name)
        if name == "voice_watch":  # who's in voice right now: this PC's own view
            continue
        if _is_series(c) and _is_series(o):
            out[name] = _series(m, name, c, o)
        else:
            m.same_or_unsure(name, c, o)
    return out, m


# --------------------------------------------------------------------- movielib.json
def _rating_when(r: Any) -> float:
    return _when(r.get("at")) if isinstance(r, dict) else 0.0


def _night(m: Merge) -> Callable[[dict, dict], dict]:
    def both(cur: dict, other: dict) -> dict:
        out = _fill(cur, other)
        ratings = dict(cur.get("ratings") or {})
        for k, r in (other.get("ratings") or {}).items():
            mine = ratings.get(k)
            if mine is None:
                if _rating_when(r) > m.cutoff:  # rated on the other PC (an older one was taken out here)
                    ratings[k] = copy.deepcopy(r)
                    m.added.append(f"rating {k} for night {cur.get('id')}")
            elif _rating_when(r) > _rating_when(mine):
                ratings[k] = copy.deepcopy(r)
                m.added.append(f"newer rating {k} for night {cur.get('id')}")
        out["ratings"] = ratings
        return out

    return both


def _card(cur: dict, other: dict) -> dict:
    if cur.get("status") == "pending" and other.get("status") not in (None, "pending"):
        return copy.deepcopy(other)  # someone decided it on the other PC
    return _fill(cur, other)


def _history_when(e: dict) -> float:
    return _when(e.get("created"))


def _card_when(c: dict) -> float:
    return _when(c.get("at"))


def merge_movielib(cur: dict, other: dict) -> tuple[dict, Merge]:
    m = Merge()
    hc, ho = _by(cur.get("history") or [], "id"), _by(other.get("history") or [], "id")
    pc, po = dict(cur.get("pending") or {}), dict(other.get("pending") or {})
    m.note_shared(hc, ho, _history_when)
    m.note_shared(pc, po, _card_when)
    m.settle_cutoff()
    out = dict(cur)
    history = m.records("night", hc, ho, _history_when, _night(m))
    out["history"] = _as_list(cur.get("history") or [], history, "id")
    if history.keys() - hc.keys():  # nights from the other copy go in date order, like everywhere else
        out["history"].sort(key=lambda e: (e.get("date") or "9999", e.get("created", 0)))
    out["pending"] = m.records("night card", pc, po, _card_when, _card)
    wanted = {e.get("movie_id") for e in out["history"]} | {
        c.get("movie_id") for c in out["pending"].values() if isinstance(c, dict)
    }
    # A movie only the other copy has comes across if a night here needs it. Otherwise it was merged away here,
    # or Pingwin looks it up again when a nomination needs it.
    out["movies"] = m.records(
        "movie",
        dict(cur.get("movies") or {}),
        dict(other.get("movies") or {}),
        lambda mv: 0.0,
        _fill,
        keep_old=lambda mv: mv.get("id") in wanted,
    )
    for key in sorted(set(cur) | set(other)):
        if key not in ("history", "pending", "movies", "omdb"):  # omdb: today's lookup count
            m.same_or_unsure(key, cur.get(key), other.get(key))
    return out, m


# --------------------------------------------------------------------- attendance.json
PAY_RANK = {"pending": 0, "waiting": 0, "failed": 1, "skipped": 2, "paid": 3, "taken back": 4}
MONEY_MOVED = 3


def _rank(a: Any) -> int:
    return PAY_RANK.get(a.get("status"), 0) if isinstance(a, dict) else 0


def _session(m: Merge) -> Callable[[dict, dict], dict]:
    def both(cur: dict, other: dict) -> dict:
        out = _fill(cur, other)
        key = f"{cur.get('name')} ({cur.get('event_id')})"
        ended_there = other.get("finalized") and not cur.get("finalized")
        if ended_there:  # the other PC ended the event and worked out who to pay: carry on from there
            out["finalized"] = True
            out["approval"] = copy.deepcopy(other.get("approval") or cur.get("approval") or {})
            if not out["approval"]:
                out.pop("approval")
            m.added.append(f"{key} ended")
        awards = dict(cur.get("awards") or {})
        for uid, a in (other.get("awards") or {}).items():
            mine = awards.get(uid)
            # What really happened to someone's Frumples always comes across. Otherwise who to pay is this PC's
            # call, unless the event ended over there.
            if (_rank(a) >= MONEY_MOVED and _rank(a) > _rank(mine)) or (ended_there and mine is None):
                awards[uid] = copy.deepcopy(a)
                m.added.append(f"{a.get('status')} for {uid} at {key}")
        out["awards"] = awards
        approval_c, approval_o = cur.get("approval") or {}, other.get("approval") or {}
        if approval_c.get("state") == "waiting" and approval_o.get("state") not in (None, "waiting"):
            out["approval"] = copy.deepcopy(approval_o)
        seconds = dict(cur.get("seconds") or {})
        for uid, s in (other.get("seconds") or {}).items():
            seconds[uid] = max(float(seconds.get(uid) or 0), float(s or 0))
        out["seconds"] = seconds
        added, removed = list(cur.get("added") or []), list(cur.get("removed") or [])
        out["added"] = added + [u for u in other.get("added") or [] if u not in added and u not in removed]
        out["removed"] = removed + [u for u in other.get("removed") or [] if u not in removed and u not in added]
        checked = list(cur.get("checked_in") or [])
        out["checked_in"] = checked + [u for u in other.get("checked_in") or [] if u not in checked]
        return out

    return both


def _session_when(s: dict) -> float:
    return _when(s.get("started_at"))


def merge_attendance(cur: dict, other: dict) -> tuple[dict, Merge]:
    m = Merge()
    sc, so = dict(cur.get("sessions") or {}), dict(other.get("sessions") or {})
    m.note_shared(sc, so, _session_when)
    m.settle_cutoff()
    out = dict(cur)
    out["sessions"] = m.records("event", sc, so, _session_when, _session(m))
    for key in sorted(set(cur) | set(other)):
        if key != "sessions":
            m.same_or_unsure(key, cur.get(key), other.get(key))
    return out, m


MERGERS: dict[str, Callable[[dict, dict], tuple[dict, Merge]]] = {
    "movienight": merge_movienight,
    "movielib": merge_movielib,
    "attendance": merge_attendance,
}


# --------------------------------------------------------------------- the conflict copies
def original_of(path: Path) -> Path:
    return path.with_name(CONFLICT.sub("", path.name, count=1))


def copies(root: Path) -> list[Path]:
    """The conflict copies of state files (not settings), oldest first."""
    state = root / "state"
    try:
        found = [p for p in state.rglob("*.sync-conflict-*") if p.is_file() and CONFLICT.search(p.name)]
    except OSError:
        return []
    return sorted(
        (p for p in found if not {".stversions", "presence"} & set(p.relative_to(state).parts[:-1])),
        key=lambda p: CONFLICT.search(p.name).group("date", "time"),
    )


def plan(path: Path) -> tuple[str, Any, Merge | None]:
    """What to do with one conflict copy: ("tidy", None, None) when it adds nothing, ("merge", merged, merge)
    or ("leave", reason, None)."""
    original = original_of(path)
    try:
        other_text = path.read_text(encoding="utf-8")
        cur_text = original.read_text(encoding="utf-8") if original.exists() else None
    except (OSError, UnicodeDecodeError) as e:
        return "leave", f"Pingwin couldn't read it ({e})", None
    if cur_text is not None and other_text == cur_text:
        return "tidy", None, None
    merger = MERGERS.get(original.stem) if original.suffix == ".json" and original.parent.name == "state" else None
    if merger is None:
        return "leave", f"Pingwin doesn't merge {original.name} on its own", None
    if cur_text is None:
        return "leave", f"{original.name} itself is missing", None
    try:
        cur, other = json.loads(cur_text), json.loads(other_text)
    except ValueError:
        return "leave", "one of the copies is damaged", None
    if cur == other:
        return "tidy", None, None
    if not isinstance(cur, dict) or not isinstance(other, dict):
        return "leave", "it isn't laid out the way Pingwin expects", None
    merged, m = merger(cur, other)
    if m.unsure:
        return "leave", "; ".join(dict.fromkeys(m.unsure)), None
    if merged == cur:
        return "tidy", None, m
    return "merge", merged, m


def _put_away(path: Path) -> None:
    """Move a sorted-out copy into state/backups/conflicts, keeping the newest KEEP."""
    m = CONFLICT.search(path.name)
    folder = store.backups_dir() / "conflicts"
    folder.mkdir(parents=True, exist_ok=True)
    stem = original_of(path).stem
    dst = folder / f"{stem}-{m['date']}-{m['time']}-{m['device']}{path.suffix}"
    os.replace(path, dst)
    for old in sorted(folder.glob("*"), key=lambda p: p.stat().st_mtime)[:-KEEP]:
        try:
            old.unlink()
        except OSError:
            pass


def sort_out(root: Path) -> list[str]:
    """Merge or put away every conflict copy Pingwin can be sure about. Returns a line per copy it handled."""
    done: list[str] = []
    still: dict[str, str] = {}
    for path in copies(root):
        rel = path.relative_to(root).as_posix()
        name = original_of(path).name
        try:
            action, value, m = plan(path)
            if action == "leave":
                still[rel] = value
                if _logged.get(rel) != value:
                    log.info("Left the sync conflict in %s for a person: %s", name, value)
                    _logged[rel] = value
                continue
            if action == "merge":
                stem = original_of(path).stem
                store.snapshot(stem)
                store.save(stem, value)
                done.append(f"Merged the other copy of {name}: added {', '.join(m.added)}")
            else:
                done.append(f"The other copy of {name} had nothing newer, so Pingwin kept this one")
            _put_away(path)
        except Exception as e:  # never let a conflict stop the bot; it stays on the dashboard
            log.exception("Couldn't sort out the sync conflict in %s", name)
            still[rel] = f"Pingwin tried and hit an error ({e})"
    for line in done:
        log.info("%s", line)
    waiting.clear()
    waiting.update(still)
    for rel in set(_logged) - set(still):
        _logged.pop(rel, None)
    return done
