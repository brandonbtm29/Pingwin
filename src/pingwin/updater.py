"""Self-updates from GitHub: when a new release is out, Pingwin restarts and scripts/run_pingwin.cmd
installs it before starting again.

A release is a tag named vX.Y.Z on GitHub's main branch. Commits pushed to main without one are left alone,
so work in progress never reaches the PCs.

Only releases signed with a trusted key are installed: the tag must carry a signature from one of the keys in
.github/allowed_signers, as this PC already has it (the copy from the version it's running, so a new release
can't add its own key). Someone who got into the GitHub account can push a tag, but not sign it, so the PCs
won't run it.

Run as `python -m pingwin.updater --target` (scripts/run_pingwin.cmd does, after fetching) to get the commit
to install: it prints the newest release's commit, or nothing (and why, if one is being held back)."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("pingwin.updater")


async def _git(root: Path, *args: str, timeout: float = 60) -> tuple[int, str]:
    try:
        # GIT_* settings (like GIT_CONFIG_*, which can run commands) don't come along.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        proc = await asyncio.create_subprocess_exec(
            "git", *args, cwd=root, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
    except FileNotFoundError:
        return 127, "git is not installed"
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        return 1, "git timed out"
    return proc.returncode or 0, out.decode(errors="replace").strip()


REWRITTEN_LIST = ".github/rewritten-commits.txt"
SIGNERS = Path(".github") / "allowed_signers"
# One line of `git for-each-ref`: the tag's name, its object, the commit it points to and the name inside it
# (the last two are empty for a plain, unsigned tag).
RELEASE_LINE = re.compile(r"(v(\d+)\.(\d+)\.(\d+))\|([0-9a-f]{40,64})\|([0-9a-f]*)\|(.*)")
MAX_HELD_BACK = 20  # stop looking after this many releases that can't be installed
problem = ""  # why the last check found an update it won't install (shown on the dashboard), or ""
_logged = ""


def _ssh_keygen() -> str | None:
    """OpenSSH's ssh-keygen, which checks SSH signatures (Windows has it in System32, Git also bundles one)."""
    found = shutil.which("ssh-keygen")
    if found:
        return found
    for candidate in (
        Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh-keygen.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "usr" / "bin" / "ssh-keygen.exe",
    ):
        if candidate.exists():
            return str(candidate)
    return None


@dataclass(frozen=True)
class Release:
    tag: str  # like v1.2.3
    commit: str
    tag_object: str = ""  # the signed tag itself; empty for a plain tag, which can't carry a signature
    signed_name: str = ""  # the name inside the signed tag


async def releases(root: Path) -> list[Release]:
    """The releases on GitHub's main branch, as of the last fetch, newest version first."""
    code, out = await _git(
        root,
        "for-each-ref",
        "--merged=@{u}",
        "--format=%(refname:strip=2)|%(objectname)|%(*objectname)|%(tag)",
        "refs/tags/v*",
    )
    if code:
        return []  # no upstream branch
    found = []
    for line in out.splitlines():
        if m := RELEASE_LINE.fullmatch(line.strip()):
            tag, *version, obj, commit, name = m.groups()
            release = Release(tag, commit, obj, name) if commit else Release(tag, obj)
            found.append((tuple(int(n) for n in version), release))
    return [release for _, release in sorted(found, key=lambda pair: pair[0], reverse=True)]


async def release_signed(root: Path, release: Release) -> tuple[bool, str]:
    """Whether a release's tag is signed with a key in this PC's own .github/allowed_signers.
    Returns (fine to install, why not)."""
    signers = root / SIGNERS
    if not signers.exists():
        return True, ""  # a copy that doesn't use signed updates: nothing to check against
    held_back = f"so Pingwin won't install it (see {SIGNERS.as_posix()})."
    if not release.tag_object:
        return False, f"Release {release.tag} isn't signed, {held_back}"
    if release.signed_name != release.tag:  # an old release's signed tag, put back up under a newer name
        return False, f"Release {release.tag} is really {release.signed_name or 'something else'}, {held_back}"
    program = _ssh_keygen()
    if program is None:
        return False, "Pingwin can't check the update's signature: OpenSSH's ssh-keygen isn't installed."
    code, out = await _git(
        root,
        "-c",
        f"gpg.ssh.allowedSignersFile={signers}",
        "-c",
        f"gpg.ssh.program={program}",
        "-c",
        "gpg.minTrustLevel=fully",
        "verify-tag",
        release.tag_object,
    )
    if code == 0:
        return True, ""
    if "no signature found" in out:
        why = "isn't signed"
    elif 'Good "git" signature with' in out:  # a good signature, but by nobody on the list
        why = "is signed with a key that isn't on the trusted list"
    else:
        why = "has a signature that couldn't be confirmed"
        log.debug("git verify-tag %s: %s", release.tag, out)
    return False, f"Release {release.tag} {why}, {held_back}"


async def newest_release(root: Path) -> tuple[Release | None, str]:
    """The newest release this PC doesn't have yet and may install, as of the last fetch.
    Returns (the release or None, why a newer one is held back)."""
    held_back = ""
    for release in (await releases(root))[:MAX_HELD_BACK]:
        code, _ = await _git(root, "merge-base", "--is-ancestor", release.commit, "HEAD")
        if code == 0:
            break  # this PC has it, so the older ones too
        ok, why = await release_signed(root, release)
        if ok:
            return release, ""
        held_back = held_back or why
    return None, held_back


def _note(why: str) -> None:
    """Remember why an update isn't installed, and log it once (not on every check)."""
    global problem, _logged
    problem = why
    if why and why != _logged:
        log.warning("%s", why)
    _logged = why


async def history_rewritten(root: Path, target: str) -> bool:
    """GitHub's history was rewritten (e.g. to remove names) and this PC is on one of the old commits.

    GitHub lists every replaced commit in REWRITTEN_LIST; scripts/run_pingwin.cmd then switches over,
    but only when nothing was changed on this PC."""
    code, head = await _git(root, "rev-parse", "HEAD")
    if code:
        return False
    code, listed = await _git(root, "show", f"{target}:{REWRITTEN_LIST}")
    if code or head.strip() not in {line.strip() for line in listed.splitlines()}:
        return False
    log.info("GitHub's history was tidied up; this PC will switch to it")
    return True


async def update_available(root: Path) -> bool:
    """True when GitHub has a newer release that can be fast-forwarded to cleanly."""
    if not (root / ".git").exists():
        return False
    code, out = await _git(root, "fetch", "--quiet")
    if code:
        log.debug("git fetch failed: %s", out)
        return False
    release, why = await newest_release(root)
    if release is None:
        _note(why)
        return False  # already current, no releases yet, or a release that's held back
    code, _ = await _git(root, "merge-base", "--is-ancestor", "HEAD", release.commit)
    if code and not await history_rewritten(root, release.commit):
        log.warning("Local commits differ from GitHub; skipping auto-update until that's sorted out")
        return False
    code, out = await _git(root, "status", "--porcelain", "--untracked-files=no")
    if code or out:
        log.warning("Uncommitted code changes on this PC; skipping auto-update")
        return False
    _note("")
    log.info("Release %s is on GitHub", release.tag)
    return True


def main(argv: list[str]) -> int:
    if argv[1:2] != ["--target"]:
        print("Usage: python -m pingwin.updater --target", file=sys.stderr)
        return 2
    release, why = asyncio.run(newest_release(Path.cwd()))
    if release:
        print(release.commit)  # the only thing on stdout: run_pingwin.cmd reads it
    elif why:
        print(why, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
