"""Commit HA configuration changes without pulling or staging host state."""

import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
BRANCH = "refs/heads/main"
REPO = "Yazracor/Home-Assistant-Config"
ORIGINS = {
    prefix + REPO + suffix
    for prefix in ("https://github.com/", "ssh://git@github.com/", "git@github.com:")
    for suffix in ("", ".git")
}
# The UI writes YAML, the Marketplace also installs whole component trees.
# Keep exclusions in .gitignore, including for files tracked before exclusion.
CONFIG = (
    ":(top,glob)*.yaml", ":(top,glob)*.yml", ":(top,glob)*.csv",
    ":(top,glob)*.sh", "KNX.xml", "automations", "blueprints",
    "custom_components", "custom_templates", "dashboards", "devscripts",
    "integrations", "knx", "packages", "python_scripts", "scenes", "scripts",
    "themes", "tools", "virtual", "www/community",
)


def git(*args, paths=None, timeout=10):
    """Keep command output (including any remote credentials) out of HA logs."""
    data = None
    if paths is not None:
        data = b"".join(os.fsencode(name) + b"\0" for name in sorted(paths))
        args = ("--literal-pathspecs", *args, "--pathspec-from-file=-", "--pathspec-file-nul")
    result = subprocess.run(
        ["git", *args], cwd=ROOT, input=data, capture_output=True, timeout=timeout,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"},
    )
    if result.returncode:
        reason = "Git-Fehler"
        for marker, message in (
            (b"Permission denied", "Zugriff verweigert"),
            (b"Host key verification failed", "SSH-Host unbekannt oder geändert"),
            (b"non-fast-forward", "Remote-Stand geändert"),
            (b"fetch first", "Remote-Stand geändert"),
            (b"GH013", "GitHub-Repository-Regel verletzt"),
            (b"index.lock", "Git-Index gesperrt"),
        ):
            if marker in result.stderr:
                reason = message
                break
        command = args[1] if paths is not None else args[0]
        raise RuntimeError(f"git {command} fehlgeschlagen ({result.returncode}): {reason}")
    return os.fsdecode(result.stdout).rstrip("\n")


def files(*flags):
    return set(filter(None, git("ls-files", "-z", *flags, "--", *CONFIG).split("\0")))


def changes():
    tracked = files("--modified", "--deleted")
    ignored = files("--cached", "--ignored", "--exclude-per-directory=.gitignore")
    new = files("--others", "--exclude-standard")
    selected = (tracked - ignored) | new
    for name in selected:
        path = ROOT / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise RuntimeError("Symlink oder Sonderdatei im Snapshot. Bitte prüfen.")
    return selected, new


def check_repository(gitdir):
    if git("symbolic-ref", "HEAD") != BRANCH:
        raise RuntimeError("Der Snapshot ist nur auf main erlaubt.")
    for flags in ((), ("--push",)):
        if git("remote", "get-url", *flags, "--all", "origin") not in ORIGINS:
            raise RuntimeError("Unerwartetes Git-Ziel. origin prüfen.")
    if any((gitdir / name).exists() for name in (
        "index.lock", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
        "rebase-apply", "rebase-merge", "sequencer",
    )) or git("ls-files", "-u") or git("diff", "--cached", "--name-only", "-z", "HEAD"):
        raise RuntimeError("Git-Vorgang, Konflikt oder vorgemerkte Änderungen. Bitte prüfen.")


def snapshot(gitdir):
    if any((ROOT / marker).exists() for marker in (
        ".pending_knx_area_assignment", ".pending_knx_area_assignment.lock",
    )):
        print("CSV-Lauf aktiv. Nächsten Zeitplan abwarten.")
        return
    check_repository(gitdir)
    head = git("rev-parse", "HEAD")
    pending = gitdir / "ha-snapshot.pending"
    selected, new = changes()
    if not selected and not pending.exists():
        print("Keine Konfigurationsänderungen.")
        return

    remote = git("ls-remote", "--exit-code", "origin", BRANCH, timeout=12).split()[0]
    if pending.exists():
        # A previous push may have succeeded despite a lost response.
        if pending.read_text().strip() != head:
            raise RuntimeError("HEAD hat sich seit dem ausstehenden Snapshot geändert.")
        if remote == head:
            pending.unlink()
        elif git("rev-parse", "HEAD^") == remote:
            push(head, pending)
            return
    if remote != head:
        raise RuntimeError("main und origin/main weichen ab. Kein automatischer Merge.")
    if not selected:
        return
    check_repository(gitdir)
    if git("rev-parse", "HEAD") != head:
        raise RuntimeError("HEAD hat sich während der Prüfung geändert.")
    # --only leaves unrelated index entries intact, even if staged concurrently.
    # Newly installed files must be known to Git before commit --only can use them.
    if new:
        git("add", "--intent-to-add", paths=new)
    try:
        git("commit", "--only", "-m", "HA snapshot " + time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            paths=selected)
    except (RuntimeError, subprocess.TimeoutExpired):
        if new and git("rev-parse", "HEAD") == head:
            git("restore", "--staged", paths=new)
        raise
    commit = git("rev-parse", "HEAD")
    if git("rev-parse", "HEAD^") != head:
        raise RuntimeError("Gleichzeitige Git-Änderung. Snapshot nicht gepusht.")
    pending.write_text(commit + "\n")
    push(commit, pending)


def push(commit, pending):
    check_repository(pending.parent)
    if git("rev-parse", "HEAD") != commit:
        raise RuntimeError("HEAD hat sich vor dem Push geändert.")
    git("push", "--no-follow-tags", "origin", f"{commit}:{BRANCH}", timeout=20)
    pending.unlink()
    print(f"HA-Snapshot {commit[:12]} auf origin/main veröffentlicht.")


def main():
    gitdir = Path(git("rev-parse", "--absolute-git-dir"))
    if Path(git("rev-parse", "--show-toplevel")).resolve() != ROOT:
        raise RuntimeError("Falsches Arbeitsverzeichnis.")
    with (gitdir / "ha-snapshot.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        snapshot(gitdir)


if __name__ == "__main__":
    try:
        if not Path("/config").is_dir() or not ROOT.samefile("/config"):
            sys.exit("Git-Snapshots laufen nur im HA-Checkout unter /config.")
        main()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"HA-Snapshot: {exc}")
