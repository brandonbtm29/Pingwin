"""Merging SyncThing conflict copies of the state files (syncmerge)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from pingwin import syncmerge

STAMP = ".sync-conflict-20261211-214737-FEPCXDF"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("PINGWIN_DATA", str(tmp_path))
    (tmp_path / "state").mkdir()
    syncmerge.waiting.clear()
    syncmerge._logged.clear()
    return tmp_path


def write(root: Path, name: str, data, conflict: bool = False) -> Path:
    stem, dot, ext = name.rpartition(".")
    p = root / "state" / (f"{stem}{STAMP}.{ext}" if conflict else name)
    p.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
    return p


def read(root: Path, name: str):
    return json.loads((root / "state" / name).read_text(encoding="utf-8"))


def nom(i, added):
    return {"id": f"n{i}", "title": f"Movie {i}", "added": added}


def poll(pid, created, status="open", ballots=None):
    return {"pid": pid, "created": created, "status": status, "ballots": ballots or {}, "message_id": 1}


def movienight(**mmm):
    data = {
        "nominations": [nom(1, "2026-11-01T00:00:00+00:00"), nom(2, "2026-12-01T00:00:00+00:00")],
        "polls": [poll("old", "2026-11-20T00:00:00+00:00", "done"), poll("ee3c", "2026-12-08T00:00:00+00:00")],
        "auto_poll": "2026-12-08",
    }
    data.update(mmm)
    return {"mmm": data, "voice_watch": {}}


def test_an_out_of_date_copy_with_nothing_new_is_put_away(root):
    """2026-12-11: the backup's copy only had older things: a ballot changed since, the old auto-poll day, a voice
    check that had finished, and a November poll tidied away here."""
    cur = movienight()
    cur["mmm"]["polls"] = [poll("ee3c", "2026-12-08T00:00:00+00:00", "done", {"7": ["a", "b"]})]
    cur["mmm"]["auto_poll"] = "2026-12-11"
    other = movienight()
    other["mmm"]["polls"] = [
        poll("c726", "2026-11-20T00:00:00+00:00", "done"),
        poll("ee3c", "2026-12-08T00:00:00+00:00", "done", {"7": ["b", "a"]}),
    ]
    other["voice_watch"] = {"fff": {"started": 1}}
    write(root, "movienight.json", cur)
    copy_path = write(root, "movienight.json", other, conflict=True)

    done = syncmerge.sort_out(root)

    assert done == ["The other copy of movienight.json had nothing newer, so Pingwin kept this one"]
    assert read(root, "movienight.json") == cur
    assert not copy_path.exists()
    kept = list((root / "state" / "backups" / "conflicts").iterdir())
    assert [p.name for p in kept] == ["movienight-20261211-214737-FEPCXDF.json"]
    assert syncmerge.waiting == {}


def test_what_the_other_pc_added_during_a_handover_is_merged(root):
    cur = movienight()
    other = movienight()
    other["mmm"]["nominations"].append(nom(3, "2026-12-12T01:00:00+00:00"))  # nominated on the backup
    other["mmm"]["nominations"][1]["watched"] = "2026-12-12"  # and it marked one watched
    other["mmm"]["polls"][1]["ballots"] = {"8": ["n2"]}  # someone voted there
    other["mmm"]["auto_poll"] = "2026-12-12"
    cur["mmm"]["polls"][1]["ballots"] = {"7": ["n1"]}  # and someone voted here
    write(root, "movienight.json", cur)
    write(root, "movienight.json", other, conflict=True)

    (line,) = syncmerge.sort_out(root)

    assert line == "Merged the other copy of movienight.json: added mmm nomination n3"
    got = read(root, "movienight.json")["mmm"]
    assert [n["id"] for n in got["nominations"]] == ["n1", "n2", "n3"]
    assert got["nominations"][1]["watched"] == "2026-12-12"
    assert got["polls"][1]["ballots"] == {"7": ["n1"], "8": ["n2"]}
    assert got["auto_poll"] == "2026-12-12"


def test_a_poll_the_other_pc_ended_stays_ended(root):
    cur = movienight()
    other = movienight()
    other["mmm"]["polls"][1].update(status="done", end_sent=True, result={"winners": ["n2"]})
    write(root, "movienight.json", cur)
    write(root, "movienight.json", other, conflict=True)
    syncmerge.sort_out(root)
    p = read(root, "movienight.json")["mmm"]["polls"][1]
    assert p["status"] == "done" and p["end_sent"] and p["result"] == {"winners": ["n2"]}


def test_a_queue_the_other_pc_moved_on_is_left_for_a_person(root):
    queue = {"name": "Terminator", "items": [1, 2], "logged_for": "2026-12-11"}
    cur = movienight(queue=queue)
    other = movienight(queue={**queue, "items": [2], "logged_for": "2026-12-18"})
    write(root, "movienight.json", cur)
    copy_path = write(root, "movienight.json", other, conflict=True)

    assert syncmerge.sort_out(root) == []
    assert copy_path.exists() and read(root, "movienight.json") == cur
    rel = copy_path.relative_to(root).as_posix()
    assert syncmerge.waiting == {rel: "mmm's queue is different in the other copy"}

    # An out-of-date queue is fine: this PC's is newer.
    write(root, "movienight.json", movienight(queue={**queue, "logged_for": "2026-12-04", "items": [0, 1, 2]}), True)
    assert len(syncmerge.sort_out(root)) == 1 and syncmerge.waiting == {}


def library():
    return {
        "movies": {"t1": {"id": "t1", "title": "The Terminator"}},
        "history": [
            {"id": "h1", "movie_id": "t1", "date": "2026-12-11", "created": 1000.0, "ratings": {"7": {"at": 1100.0}}}
        ],
        "pending": {"c1": {"id": "c1", "at": 900.0, "status": "approved"}},
        "omdb": {"day": "2026-12-12", "used": 4},
    }


def test_nights_ratings_and_night_cards_from_the_other_pc(root):
    cur = library()
    other = library()
    other["movies"]["t2"] = {"id": "t2", "title": "Terminator 2"}
    other["movies"]["dup"] = {"id": "dup", "title": "Merged away here"}
    other["history"].append({"id": "h2", "movie_id": "t2", "date": "2026-12-18", "created": 2000.0, "ratings": {}})
    other["history"][0]["ratings"]["8"] = {"at": 1600.0, "score": 9}  # rated over there
    other["history"][0]["ratings"]["7"] = {"at": 1300.0, "score": 7}  # and someone re-rated over there
    other["pending"]["c2"] = {"id": "c2", "at": 1900.0, "status": "pending", "movie_id": "t2"}
    other["omdb"] = {"day": "2026-12-12", "used": 9}
    cur["pending"]["c3"] = {"id": "c3", "at": 1500.0, "status": "pending"}
    other["pending"]["c3"] = {"id": "c3", "at": 1500.0, "status": "approved", "decided_by": "Mod A"}
    write(root, "movielib.json", cur)
    write(root, "movielib.json", other, conflict=True)

    (line,) = syncmerge.sort_out(root)

    got = read(root, "movielib.json")
    assert [e["id"] for e in got["history"]] == ["h1", "h2"]
    assert got["history"][0]["ratings"] == {"7": {"at": 1300.0, "score": 7}, "8": {"at": 1600.0, "score": 9}}
    assert set(got["movies"]) == {"t1", "t2"}  # the night needs t2; the duplicate stays gone
    assert got["pending"]["c2"]["status"] == "pending" and got["pending"]["c3"]["decided_by"] == "Mod A"
    assert got["omdb"]["used"] == 4
    assert "night h2" in line and "movie t2" in line


def test_old_ratings_and_nights_taken_out_here_stay_out(root):
    cur = library()
    cur["history"][0]["ratings"] = {}  # a rating removed here
    cur["history"].append({"id": "h3", "movie_id": "t1", "date": "2026-12-12", "created": 3000.0, "ratings": {}})
    other = library()
    other["history"].insert(0, {"id": "h0", "movie_id": "t1", "date": "2026-11-01", "created": 500.0})  # removed
    other["history"].append({"id": "h3", "movie_id": "t1", "date": "2026-12-12", "created": 3000.0, "ratings": {}})
    write(root, "movielib.json", cur)
    write(root, "movielib.json", other, conflict=True)
    assert syncmerge.sort_out(root) == ["The other copy of movielib.json had nothing newer, so Pingwin kept this one"]
    assert read(root, "movielib.json") == cur


def session(**kw):
    s = {
        "event_id": 1,
        "name": "FFF",
        "started_at": 5000.0,
        "seconds": {"7": 3600.0},
        "open": {},
        "checked_in": [],
        "added": [],
        "removed": [],
    }
    s.update(kw)
    return s


def test_a_payment_made_on_the_other_pc_is_never_forgotten(root):
    """Nobody gets paid twice because one PC didn't hear about the other's payment."""
    old = session(started_at=1000.0, finalized=True, awards={"7": {"amount": 10, "status": "paid"}})
    cur = {
        "sessions": {
            "1-old": old,
            "1-a": session(finalized=True, awards={"7": {"amount": 10, "status": "failed"}}),
            "1-b": session(finalized=True, awards={"7": {"amount": 10, "status": "taken back"}}),
            "1-c": session(seconds={"7": 600.0, "8": 60.0}),
        }
    }
    other = copy.deepcopy(cur)
    other["sessions"]["1-a"]["awards"] = {
        "7": {"amount": 10, "status": "paid"},
        "9": {"amount": 10, "status": "paid"},
        "5": {"amount": 10, "status": "pending"},  # not paid: whether to pay them is this PC's call
    }
    other["sessions"]["1-b"]["awards"]["7"]["status"] = "paid"  # older news: it was taken back here since
    other["sessions"]["1-c"].update(
        finalized=True,
        seconds={"7": 3600.0},
        added=["9"],
        approval={"state": "waiting", "card": [2, 3]},
        awards={"7": {"amount": 10, "status": "waiting"}, "9": {"amount": 10, "status": "waiting"}},
    )
    other["sessions"]["1-new"] = session(event_id=2, name="MMM", started_at=9000.0)  # began over there
    del other["sessions"]["1-old"]
    other["sessions"]["1-pruned"] = session(started_at=10.0)  # long gone here
    write(root, "attendance.json", cur)
    write(root, "attendance.json", other, conflict=True)

    (line,) = syncmerge.sort_out(root)

    got = read(root, "attendance.json")["sessions"]
    assert set(got) == {"1-old", "1-a", "1-b", "1-c", "1-new"}
    assert got["1-a"]["awards"] == {"7": {"amount": 10, "status": "paid"}, "9": {"amount": 10, "status": "paid"}}
    assert got["1-b"]["awards"]["7"]["status"] == "taken back"
    c = got["1-c"]  # ended over there, waiting for a mod: carry on from there, with everyone's time
    assert c["finalized"] and c["approval"] == {"state": "waiting", "card": [2, 3]}
    assert {u: a["status"] for u, a in c["awards"].items()} == {"7": "waiting", "9": "waiting"}
    assert c["seconds"] == {"7": 3600.0, "8": 60.0} and c["added"] == ["9"]
    assert "paid for 9 at FFF (1)" in line and "FFF (1) ended" in line and "event 1-new" in line


def test_files_without_rules_settings_and_damaged_copies_are_left_for_a_person(root):
    write(root, "events.json", {"1": {"next": "a"}})
    events = write(root, "events.json", {"1": {"next": "b"}}, conflict=True)
    write(root, "timezones.json", {"7": "UTC"})
    same = write(root, "timezones.json", {"7": "UTC"}, conflict=True)
    write(root, "attendance.json", {"sessions": {}})
    broken = write(root, "attendance.json", "{not json", conflict=True)
    (root / "config.toml").write_text("a = 1\n")
    settings = root / f"config{STAMP}.toml"
    settings.write_text("a = 2\n")

    done = syncmerge.sort_out(root)

    assert done == ["The other copy of timezones.json had nothing newer, so Pingwin kept this one"]
    assert not same.exists() and events.exists() and broken.exists() and settings.exists()
    assert syncmerge.waiting == {
        events.relative_to(root).as_posix(): "Pingwin doesn't merge events.json on its own",
        broken.relative_to(root).as_posix(): "one of the copies is damaged",
    }


def test_copies_with_nothing_in_common_are_left_for_a_person(root):
    write(root, "attendance.json", {"sessions": {"1-a": session()}})
    write(root, "attendance.json", {"sessions": {"1-b": session(started_at=1.0)}}, conflict=True)
    assert syncmerge.sort_out(root) == []
    assert list(syncmerge.waiting.values()) == ["the two copies have nothing in common to go by"]
