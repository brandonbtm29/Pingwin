"""The macOS scripts, run in a copy of the folder with a stand-in for Python and Pingwin: nothing connects anywhere."""

import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "scripts" / "macos"
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="these are for Macs")
only_mac = pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS's own tools")

FAKE_PYTHON = """#!/bin/bash
# `python -m pingwin`: notes the start, then does what the next line of `plan` says
case "$*" in
*updater*) exit 0 ;;
"-m pingwin") ;;
*) exit 0 ;;
esac
echo start >>starts
next="$(head -n 1 plan)"
sed 1d plan >plan2 && mv plan2 plan
[ "$next" = wait ] && exec sleep 60
exit "$next"
"""


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Ping win"  # a space, like "GitHub Projects"
    (root / "scripts").mkdir(parents=True)
    shutil.copytree(SCRIPTS, root / "scripts" / "macos")
    python = root / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(FAKE_PYTHON)
    python.chmod(0o755)
    yield root
    subprocess.run(["/bin/bash", str(root / "scripts/macos/stop_pingwin.sh")], capture_output=True)


def env(root: Path) -> dict:
    return os.environ | {"PINGWIN_RESTART_WAIT": "0", "PINGWIN_NO_DIALOGS": "1", "HOME": str(root.parent)}


def script(root: Path, name: str, *args: str) -> subprocess.CompletedProcess:
    path = root / "scripts" / "macos" / name
    return subprocess.run(["/bin/bash", str(path), *args], env=env(root), capture_output=True, text=True, timeout=60)


def starts(root: Path) -> int:
    return len((root / "starts").read_text().splitlines()) if (root / "starts").exists() else 0


def wait_for(check, seconds=10):
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "it didn't happen"
        time.sleep(0.05)


def test_it_restarts_after_a_crash_or_an_update_and_stops_when_asked(folder):
    (folder / "plan").write_text("1\n3\n143\n5\n")
    ran = script(folder, "run_pingwin.sh")
    assert ran.returncode == 0 and starts(folder) == 4 and "was stopped" in ran.stdout
    assert not (folder / ".pingwin-runner.pid").exists()


@pytest.mark.parametrize("code", [2, 4])
def test_it_gives_up_on_a_settings_problem_or_a_second_copy(folder, code):
    (folder / "plan").write_text(f"{code}\n1\n")
    assert script(folder, "run_pingwin.sh").returncode == code and starts(folder) == 1


def test_start_hidden_only_once_then_stop(folder):
    (folder / "plan").write_text("wait\nwait\n")
    began = time.monotonic()
    assert script(folder, "start_hidden.sh").returncode == 0
    assert time.monotonic() - began < 5  # it doesn't wait for Pingwin
    wait_for(lambda: starts(folder) == 1)
    assert script(folder, "run_pingwin.sh").returncode == 4  # a second one leaves
    assert "is stopped" in script(folder, "stop_pingwin.sh").stdout
    assert starts(folder) == 1 and not (folder / ".pingwin-runner.pid").exists()
    assert "isn't running" in script(folder, "stop_pingwin.sh").stdout


def test_a_leftover_pid_file_doesnt_block_it(folder):
    (folder / ".pingwin-runner.pid").write_text(f"{os.getpid()}\n")  # some other program has that number now
    (folder / "plan").write_text("5\n")
    assert "isn't running" in script(folder, "stop_pingwin.sh").stdout
    assert script(folder, "run_pingwin.sh").returncode == 0 and starts(folder) == 1


def test_an_update_is_installed_before_starting(folder, tmp_path):
    def git(cwd, *args):
        who = ["-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        done = subprocess.run(["git", *who, *args], cwd=cwd, check=True, capture_output=True, text=True)
        return done.stdout.strip()

    (folder / ".gitignore").write_text("/.venv/\n/plan*\n/starts\n/pip\n/.pingwin-runner.pid\n")
    git(folder, "init", "-q", "-b", "main")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "one")
    git(tmp_path, "clone", "-q", "--bare", str(folder), "origin.git")
    git(folder, "remote", "add", "origin", str(tmp_path / "origin.git"))
    git(tmp_path, "clone", "-q", "origin.git", "work")
    run = tmp_path / "work" / "scripts" / "macos" / "run_pingwin.sh"
    run.write_text(run.read_text().replace("Pingwin was stopped.", "The new script stopped."))
    git(tmp_path / "work", "commit", "-qam", "two")
    git(tmp_path / "work", "push", "-q", "origin", "HEAD:main")
    new = git(tmp_path / "work", "rev-parse", "HEAD")
    python = folder / ".venv" / "bin" / "python"
    python.write_text(
        FAKE_PYTHON.replace("*updater*) exit 0", f"*updater*) [ -e pip ] || echo {new}; exit 0").replace(
            "*) exit 0 ;;\nesac", '*"pip install"*) echo pip >>pip; exit 0 ;;\n*) exit 0 ;;\nesac'
        )
    )
    (folder / "plan").write_text("5\n")
    ran = script(folder, "run_pingwin.sh")
    assert ran.returncode == 0 and "The new script stopped." in ran.stdout, ran.stdout + ran.stderr
    assert git(folder, "rev-parse", "HEAD") == new and (folder / "pip").read_text() == "pip\n" and starts(folder) == 1


def test_setup_writes_this_macs_settings(folder, monkeypatch):
    from dotenv import dotenv_values

    data = folder.parent / "Shared settings"
    data.mkdir()
    ran = script(folder, "setup.sh", "--data", str(data), "--name", "MY-MAC", "--laptop", "yes")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    wrote = dotenv_values(folder / ".env")
    assert wrote["PINGWIN_DATA"] == str(data) and wrote["PINGWIN_NODE"] == "MY-MAC"
    for name, value in wrote.items():
        monkeypatch.setenv(name, value)
    from pingwin.config import Node, load_node

    assert load_node() == Node("MY-MAC", laptop=True, old_files_ok=True)
    assert "left alone" in script(folder, "setup.sh", "--data", "/nowhere", "--name", "X").stdout


@only_mac
def test_start_at_sign_in_and_undo(folder):
    plist = folder.parent / "Library" / "LaunchAgents" / "io.github.brandonbtm29.pingwin.plist"
    assert script(folder, "install_autostart.sh").returncode == 0
    job = plistlib.loads(plist.read_bytes())
    assert job["ProgramArguments"] == ["/bin/bash", str(folder.resolve() / "scripts/macos/run_pingwin.sh")]
    assert job["RunAtLoad"] is True and job["EnvironmentVariables"] == {"PINGWIN_HIDDEN": "1"}
    assert starts(folder) == 0  # not started now
    script(folder, "remove_autostart.sh")
    assert not plist.exists()


@only_mac
def test_the_dashboard_app(folder, tmp_path):
    shutil.copytree(SCRIPTS.parent.parent / "assets", folder / "assets")
    ran = script(folder, "make_app.sh", str(tmp_path))
    app = tmp_path / "Pingwin Dashboard.app"
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert ran.returncode == 0 and info["CFBundleName"] == "Pingwin Dashboard"
    assert (app / "Contents" / "Resources" / "pingwin.icns").stat().st_size > 10_000
    assert "open_dashboard.sh" in (app / "Contents" / "MacOS" / info["CFBundleExecutable"]).read_text()
    assert script(folder, "make_app.sh", str(tmp_path)).returncode == 0  # again, over the old one
