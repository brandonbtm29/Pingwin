"""PCs install only releases (vX.Y.Z tags on main) signed with a trusted key (.github/allowed_signers)."""

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from pingwin import updater

pytestmark = pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="needs OpenSSH's ssh-keygen")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def key(tmp: Path, name: str) -> tuple[Path, str]:
    path = tmp / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(path)], check=True)
    return path, (tmp / f"{name}.pub").read_text().split(" ", 2)[:2]


def signing(signing_key: Path) -> list[str]:
    program = shutil.which("ssh-keygen")
    return ["-c", "gpg.format=ssh", "-c", f"gpg.ssh.program={program}", "-c", f"user.signingkey={signing_key}"]


def as_someone(repo: Path, *args: str, signed: bool = False) -> None:
    try:
        git(repo, "-c", "user.name=T", "-c", "user.email=t@example.com", *args)
    except subprocess.CalledProcessError as e:  # e.g. OpenSSH refusing a key file other users can read
        if not signed:
            raise
        pytest.skip(f"can't sign here: {e.stderr.strip()[:200]}")


def commit(repo: Path, text: str) -> None:
    (repo / "file.txt").write_text(text)
    git(repo, "add", "-A")
    as_someone(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", text)  # (some machines sign by default)


def tag(repo: Path, name: str, signing_key: Path | None = None, *, plain: bool = False) -> None:
    if plain:
        as_someone(repo, "-c", "tag.gpgsign=false", "tag", name)
    elif signing_key:
        as_someone(repo, *signing(signing_key), "tag", "-s", "-m", name, name, signed=True)
    else:
        as_someone(repo, "-c", "tag.gpgsign=false", "tag", "-a", "-m", name, name)


@pytest.fixture
def repos(tmp_path):
    """GitHub (a bare repo), the PC's copy of it, and a trusted and an unknown key."""
    trusted, trusted_pub = key(tmp_path, "trusted")
    other, _ = key(tmp_path, "other")
    origin, work, pc = tmp_path / "origin.git", tmp_path / "work", tmp_path / "pc"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(work))
    (work / ".github").mkdir()
    (work / ".github" / "allowed_signers").write_text(f't@example.com namespaces="git" {" ".join(trusted_pub)}\n')
    commit(work, "one")
    tag(work, "v1.0.0", trusted)
    git(work, "push", "-q", "origin", "HEAD:main", "--tags")
    git(tmp_path, "clone", "-q", str(origin), str(pc))
    return work, pc, trusted, other


def push(work: Path, text: str) -> None:
    commit(work, text)
    git(work, "push", "-q", "origin", "HEAD:main")


def release(work: Path, name: str, signing_key: Path | None = None, *, plain: bool = False) -> str:
    """Push a commit and then its tag, like a real release. Returns the commit."""
    push(work, name)
    tag(work, name, signing_key, plain=plain)
    git(work, "push", "-q", "origin", f"refs/tags/{name}")
    return git(work, "rev-parse", "HEAD")


def check(pc: Path) -> tuple[bool, str]:
    return asyncio.run(updater.update_available(pc)), updater.problem


def target(pc: Path, monkeypatch, capfd) -> tuple[str, str]:
    """What run_pingwin.cmd gets from `--target`: (the commit to install, what the window shows)."""
    monkeypatch.chdir(pc)
    git(pc, "fetch", "-q")
    capfd.readouterr()
    assert updater.main(["x", "--target"]) == 0
    out, err = capfd.readouterr()
    return out.strip(), err.strip()


def test_a_push_without_a_release_changes_nothing(repos):
    work, pc, trusted, _ = repos
    assert check(pc) == (False, "")  # nothing new
    push(work, "work in progress")
    assert check(pc) == (False, "")
    # Tagging later, once CI passed, is enough: no new commit needed.
    tag(work, "v1.1.0", trusted)
    git(work, "push", "-q", "origin", "refs/tags/v1.1.0")
    assert check(pc) == (True, "")


def test_only_releases_signed_with_a_trusted_key(repos):
    work, pc, trusted, other = repos
    release(work, "v1.1.0", plain=True)
    available, why = check(pc)
    assert not available and "v1.1.0 isn't signed" in why
    release(work, "v1.2.0")  # a tag with a message, but no signature
    available, why = check(pc)
    assert not available and "v1.2.0 isn't signed" in why
    release(work, "v1.3.0", other)
    available, why = check(pc)
    assert not available and "v1.3.0 is signed with a key that isn't on the trusted list" in why
    release(work, "v1.4.0", trusted)
    assert check(pc) == (True, "")


def test_a_release_cant_trust_its_own_key(repos):
    work, pc, trusted, other = repos
    other_pub = (other.parent / "other.pub").read_text().split(" ", 2)[:2]
    with (work / ".github" / "allowed_signers").open("a") as f:
        f.write(f'intruder namespaces="git" {" ".join(other_pub)}\n')
    release(work, "v1.1.0", other)
    # The PC checks against the list it already has, so the new key doesn't count.
    available, why = check(pc)
    assert not available and "isn't on the trusted list" in why


def test_an_old_signed_tag_under_a_newer_name_is_refused(repos):
    work, pc, trusted, _ = repos
    release(work, "v1.1.0", trusted)
    git(work, "push", "-q", "origin", "refs/tags/v1.1.0:refs/tags/v9.0.0", ":refs/tags/v1.1.0")
    available, why = check(pc)
    assert not available and "v9.0.0 is really v1.1.0" in why


def test_the_newest_version_wins_and_other_tags_are_ignored(repos, monkeypatch, capfd):
    work, pc, trusted, _ = repos
    release(work, "v1.9.0", trusted)
    newest = release(work, "v1.10.0", trusted)  # 1.10 is after 1.9
    release(work, "v2.0.0-beta", trusted)
    release(work, "vacation", trusted)
    assert target(pc, monkeypatch, capfd) == (newest, "")
    # A release that can't be installed doesn't block the good one before it.
    release(work, "v3.0.0", plain=True)
    assert target(pc, monkeypatch, capfd) == (newest, "")
    # A signed tag that isn't on main (like a test branch) doesn't count.
    git(work, "checkout", "-q", "-b", "experiment")
    commit(work, "experiment")
    tag(work, "v4.0.0", trusted)
    git(work, "push", "-q", "origin", "refs/tags/v4.0.0")
    git(pc, "fetch", "-q", "--tags")
    assert target(pc, monkeypatch, capfd) == (newest, "")


def test_a_pc_never_goes_back(repos, monkeypatch, capfd):
    work, pc, trusted, _ = repos
    release(work, "v1.1.0", trusted)
    push(work, "after the release")
    git(pc, "pull", "-q", "--ff-only")  # this PC is already past the newest release
    assert check(pc) == (False, "")
    assert target(pc, monkeypatch, capfd) == ("", "")


def test_changes_on_this_pc_are_left_alone(repos):
    work, pc, trusted, _ = repos
    release(work, "v1.1.0", trusted)
    (pc / "file.txt").write_text("edited here")
    assert check(pc)[0] is False
    git(pc, "checkout", "-q", "file.txt")
    assert check(pc)[0] is True
    commit(pc, "a commit of its own")
    assert check(pc)[0] is False


def test_the_start_script_installs_the_release_not_the_newest_commit(repos, monkeypatch, capfd):
    work, pc, trusted, _ = repos
    assert target(pc, monkeypatch, capfd) == ("", "")  # nothing new
    wanted = release(work, "v1.1.0", trusted)
    push(work, "work in progress")
    commit_to_install, _ = target(pc, monkeypatch, capfd)
    assert commit_to_install == wanted
    git(pc, "merge", "-q", "--ff-only", commit_to_install)
    assert target(pc, monkeypatch, capfd) == ("", "")
    release(work, "v1.2.0", plain=True)
    commit_to_install, shown = target(pc, monkeypatch, capfd)
    assert commit_to_install == "" and "isn't signed" in shown


def test_a_rewritten_history_is_followed_to_the_release(repos):
    work, pc, trusted, _ = repos
    old = git(pc, "rev-parse", "HEAD")
    git(work, "checkout", "-q", "--orphan", "tidy")
    (work / ".github" / "rewritten-commits.txt").write_text(f"{old}\n")
    commit(work, "tidied up")
    tag(work, "v1.1.0", trusted)
    git(work, "push", "-q", "--force", "origin", "HEAD:main", "refs/tags/v1.1.0")
    assert check(pc) == (True, "")


def test_the_start_script_survives_being_replaced():
    """An update replaces run_pingwin.cmd while cmd.exe is running it, and cmd.exe carries on from the same byte
    position. These lines must end where they ended in 0.52.1 and every version since (as CRLF, like on Windows)."""
    script = (Path(__file__).parent.parent / "scripts" / "run_pingwin.cmd").read_bytes()
    script = script.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    call = b"call :update\r\n"
    merge = b"git merge --ff-only --quiet %TARGET% 2>nul || call :rewritten\r\n"
    assert script.index(call) + len(call) == 387
    assert script.index(merge) + len(merge) == 1819
