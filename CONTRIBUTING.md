# Contributing to Pingwin

Thanks for helping! A few ground rules:

## Never commit secrets or real server settings

- The bot token lives in `secrets.env` in the shared settings folder, never in this repo.
- `.env`, `secrets.env` and `config.toml` are git-ignored, and the pre-commit hook blocks them.
- Keep examples generic: no real member names, server IDs or channel IDs.
- If a token ever lands in a commit, reset it in the Discord Developer Portal right away.
  Removing the commit isn't enough.

## Keep standby PCs quiet

Several PCs may run Pingwin at once, and only the active one should act.

- Slash commands and buttons are already gated: standby PCs ignore them.
- Anything that runs on a timer (reminders, polls, stream checks) must check `bot.is_active` first.
- Acknowledge interactions (`defer` or `send_message`) **before** doing the work, so if two PCs
  ever overlap, only the one that acknowledged acts.

## Adding a feature

Each feature is a cog in `src/pingwin/cogs/` with its own slash commands. Add it to
`EXTENSIONS` in `bot.py`, put any user-facing text in the persona files (with a fallback in
`DEFAULT_MESSAGES`), and add a line to `CHANGELOG.md`.

## Workflow

```bash
pip install -e ".[dev]" -c constraints.txt
pip install pre-commit && pre-commit install
pytest
ruff check src tests && ruff format src tests
```

CI runs the tests on Linux, Windows and macOS with Python 3.11 to 3.13, plus a gitleaks secret scan.

## Signing commits

GitHub refuses unsigned commits on `main`, and every PC installs a release only if its tag is signed with a key
in `.github/allowed_signers` (see [Releasing](#releasing)). To sign from a computer:

1. Use an SSH key you already have (`~/.ssh/id_ed25519.pub`), or make one: `ssh-keygen -t ed25519`.
2. Tell git to sign every commit with it:
   ```bash
   git config --global gpg.format ssh
   git config --global user.signingkey ~/.ssh/id_ed25519.pub
   git config --global commit.gpgsign true
   ```
3. Add it to GitHub as a **signing key**: `gh ssh-key add ~/.ssh/id_ed25519.pub --type signing --title "My PC"`
   (or Settings → SSH and GPG keys → New SSH key, Key type: Signing Key). Then GitHub shows your commits
   as *Verified*.
4. Add the key to `.github/allowed_signers` (one line: your commit email, `namespaces="git"`, then the key)
   and publish that in a release signed with a key that's already listed. The PCs trust it from the release after that.

To check signatures yourself: `git config --global gpg.ssh.allowedSignersFile .github/allowed_signers`, then
`git log --show-signature`. Commits made on GitHub's website (like merging a pull request there) are signed
by GitHub, not by a listed key. Merge pull requests (like Dependabot's) on your PC with a signed merge commit
instead: `git fetch origin pull/12/head:pr-12`, `git merge --no-ff pr-12`, `git push`.

## Releasing

Pushing to `main` doesn't reach anyone's PC. A signed tag does:

1. Bump the version in `pyproject.toml` and `src/pingwin/__init__.py`, update `CHANGELOG.md`, and push to `main`.
2. Wait for CI to pass on that commit.
3. Tag it, signed, and push the tag:
   ```bash
   git tag -s v1.2.3 -m "Pingwin 1.2.3"
   git verify-tag v1.2.3
   git push origin v1.2.3
   ```

Every running Pingwin installs it within `[updates] check_minutes`. The name must be exactly `v` and three
numbers: anything else, like `v1.2.3-beta`, is ignored, so it's safe for trying something out. Never move or
reuse a tag, because PCs that already fetched it keep the old one. If a release is bad, publish a newer one.
