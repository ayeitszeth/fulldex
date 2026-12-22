import csv
import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path

from agent_hook_state import changed_paths, git, respond, run_hook, session_baseline


EVIDENCE_LINK = re.compile(
    r"^\s*(?:[-*]\s+)?\*{0,2}(Before|After)\*{0,2}:?\*{0,2}[ \t]+"
    r"!?\[[^\]\n]+\]\((?:<([^>\n]+)>|([^\n)]+))\)[ \t]*$",
    re.MULTILINE | re.IGNORECASE,
)
MEDIA_SIGNATURES = {
    ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff",
    ".gif": b"GIF8", ".webm": b"\x1a\x45\xdf\xa3", ".mkv": b"\x1a\x45\xdf\xa3",
    ".apng": b"\x89PNG\r\n\x1a\n",
}
TRACE_SUFFIXES = {".trace", ".perfetto-trace", ".pftrace", ".cpuprofile", ".speedscope",
                  ".etl", ".prof", ".pprof"}
EVIDENCE_INSTRUCTIONS = (
    "Capture comparable before-and-after evidence for every change. Use screenshots, video, "
    "or a performance trace. In the final reply, put each attachment on its own line as "
    "`- Before [description](/absolute/path)` and `- After [description](/absolute/path)`. "
    "Use separate existing files for the two states and repeat the pair for independent changes."
)


def fingerprint(path):
    try:
        if path.is_symlink():
            return ["link", os.readlink(path)]
        if not path.is_file():
            return None
        with path.open("rb") as source:
            mode = stat.S_IMODE(os.fstat(source.fileno()).st_mode) & 0o111
            digest = hashlib.sha256()
            for block in iter(lambda: source.read(65536), b""):
                digest.update(block)
            return [mode, digest.hexdigest()]
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


def capture_baseline(root):
    head = git(root, "rev-parse", "HEAD").decode().strip()
    started = time.time_ns()
    dirty = {name: fingerprint(root / name) for name in changed_paths(root, head)}
    return {"head": head, "started": started, "dirty": dirty}


def media_file(path):
    if path.suffix.lower() == ".trace" and path.is_dir():
        return any(item.is_file() and item.stat().st_size for item in path.rglob("*"))
    if not path.is_file() or not path.stat().st_size:
        return False
    suffix = path.suffix.lower()
    with path.open("rb") as source:
        header = source.read(16)
    if suffix in MEDIA_SIGNATURES:
        return header.startswith(MEDIA_SIGNATURES[suffix]) and path.stat().st_size > len(header)
    if suffix in {".mp4", ".mov", ".m4v", ".heic", ".avif"}:
        return header[4:8] in {b"ftyp", b"moov", b"mdat", b"wide"}
    if suffix == ".webp" or suffix == ".avi":
        return header[:4] == b"RIFF" and header[8:12] in {b"WEBP", b"AVI "}
    if suffix == ".csv":
        try:
            with path.open(newline="", encoding="utf-8-sig") as source:
                rows = csv.DictReader(source)
                row = next(rows, {})
                return all(float(row[key]) >= 0 for key in ("frame", "total", "emulate"))
        except (KeyError, TypeError, ValueError, csv.Error):
            return False
    if suffix == ".json":
        try:
            data = json.loads(path.read_bytes())
        except (ValueError, UnicodeError):
            return False
        return isinstance(data, dict) and any(data.get(key) for key in (
            "traceEvents", "profiles", "samples", "threads", "profile",
        ))
    return suffix in TRACE_SUFFIXES


def evidence_error(message, latest_change):
    captures = {"before": [], "after": []}
    for label, angled, bare in EVIDENCE_LINK.findall(message):
        path = Path(angled or bare)
        if not path.is_absolute() or not media_file(path):
            return f"The {label.title()} attachment must link to an existing local screenshot, video, or trace."
        captures[label.lower()].append(path.resolve())
    before, after = captures["before"], captures["after"]
    if not before or len(before) != len(after):
        return "The final reply is missing a Before or After attachment."
    if set(before) & set(after):
        return "Use different attachments for the before and after states."
    if max(path.stat().st_mtime_ns for path in after) < latest_change:
        return "The After attachments predate the latest change. Capture the current after state."
    return None


def review(root, state, message):
    changed = False
    latest_change = state["started"]
    dirty = state["dirty"]
    for name in changed_paths(root, state["head"]) | dirty.keys():
        path = root / name
        if name in dirty and fingerprint(path) == dirty[name]:
            continue
        changed = True
        try:
            latest_change = max(latest_change, path.lstat().st_mtime_ns)
        except (FileNotFoundError, NotADirectoryError):
            pass
    if not changed:
        return None
    error = evidence_error(message, latest_change)
    if error:
        return (
            f"{error} Go back and use tools to capture or locate the missing proof, verify it opens, "
            "and attach it in the next final reply. If the before state was missed, reproduce it "
            "from the baseline in an isolated copy or worktree. Preserve the current working tree. "
            f"{EVIDENCE_INSTRUCTIONS}"
        )
    return None


def run(event, client):
    name = event["hook_event_name"]
    with session_baseline(event, client, "evidence", capture_baseline) as (root, state, state_path):
        if state is None or name == "PreToolUse":
            respond(name)
        elif name == "UserPromptSubmit":
            respond(name, context=EVIDENCE_INSTRUCTIONS)
        elif name == "Stop":
            reason = review(root, state, event.get("last_assistant_message") or "")
            if reason is None:
                state_path.unlink()
            respond(name, reason)


if __name__ == "__main__":
    run_hook(run)
