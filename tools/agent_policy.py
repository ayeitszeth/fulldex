import csv
import fcntl
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import time
import tokenize
from collections import Counter
from pathlib import Path


C_STYLE = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".m", ".mm",
           ".java", ".js", ".jsx", ".ts", ".tsx", ".glsl", ".vert", ".frag"}
HASH_STYLE = {".sh", ".bash", ".zsh", ".cmake", ".yml", ".yaml", ".toml", ".mk"}
C_TOKENS = re.compile(
    r'R"(?P<delimiter>[^\s()\\]{0,16})\(.*?\)(?P=delimiter)"'
    r'|""".*?"""|"(?:\\.|[^"\\])*"|(?<!\w)\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`'
    r'|(?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))',
    re.DOTALL,
)
HASH_TOKENS = re.compile(
    r'\\.|"(?:\\.|[^"\\])*"|\'[^\']*\'|(?P<comment>(?<![^\s;|&()<>])#[^\n]*)',
    re.DOTALL,
)
MARKUP_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
PATCH_FILE = re.compile(r"^\*\*\* (Add|Update) File: (.+)$", re.MULTILINE)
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


def comment_style(path):
    if path.suffix in C_STYLE:
        return "c"
    if path.suffix in {".py", ".pyw"}:
        return "python"
    if path.suffix in HASH_STYLE or path.name in {"CMakeLists.txt", "Makefile", "Dockerfile"}:
        return "hash"
    if path.suffix in {".xml", ".html", ".svg", ".ui", ".qrc"}:
        return "markup"
    return None


def comments(path, data):
    style = comment_style(path)
    if not style or data is None:
        return Counter()
    source = data.decode("utf-8", errors="replace")
    if style == "python":
        found = Counter()
        try:
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type == tokenize.COMMENT and not (
                    token.start == (1, 0) and token.string.startswith("#!")
                ):
                    found[token.string] += 1
        except (tokenize.TokenError, SyntaxError):
            pass
        return found
    if style == "markup":
        return Counter(MARKUP_COMMENT.findall(source))
    if style == "c":
        source = source.replace("\\\r\n", "").replace("\\\n", "")
        tokens = C_TOKENS
    else:
        if source.startswith("#!"):
            source = source.partition("\n")[2]
        tokens = HASH_TOKENS
    return Counter(match["comment"] for match in tokens.finditer(source) if match["comment"])


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL)


def changed_paths(root, head):
    tracked = git(root, "diff", "--name-only", "-z", "--no-renames", head, "--")
    untracked = git(root, "ls-files", "-z", "--others", "--exclude-standard")
    return {os.fsdecode(name) for name in (tracked + untracked).split(b"\0") if name}


def file_state(path, collect_comments=False):
    try:
        if path.is_symlink():
            return ["link", os.readlink(path)], Counter()
        if not path.is_file():
            return None, Counter()
        with path.open("rb") as source:
            mode = stat.S_IMODE(os.fstat(source.fileno()).st_mode) & 0o111
            if collect_comments:
                data = source.read()
                digest = hashlib.sha256(data).hexdigest()
                return [mode, digest], comments(path, data)
            digest = hashlib.sha256()
            for block in iter(lambda: source.read(65536), b""):
                digest.update(block)
            return [mode, digest.hexdigest()], Counter()
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None, Counter()


def start_state(root):
    head = git(root, "rev-parse", "HEAD").decode().strip()
    started = time.time_ns()
    dirty = {}
    for name in changed_paths(root, head):
        path = root / name
        fingerprint, found = file_state(path, bool(comment_style(path)))
        dirty[name] = [fingerprint, found]
    return {"head": head, "started": started, "dirty": dirty}


def original_comments(root, state, name):
    if name in state["dirty"]:
        return Counter(state["dirty"][name][1])
    try:
        data = git(root, "show", f"{state['head']}:{name}")
    except subprocess.CalledProcessError:
        data = None
    return comments(root / name, data)


def read_source(path):
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return ""
    except (IsADirectoryError, UnicodeDecodeError):
        return None


def patch_sources(root, cwd, command):
    parts = PATCH_FILE.split(command)
    for kind, name, body in zip(parts[1::3], parts[2::3], parts[3::3]):
        path = (cwd / name).resolve()
        if not path.is_relative_to(root) or not comment_style(path):
            continue
        lines = body.splitlines()[1:]
        if kind == "Add":
            yield path, "\n".join(line[1:] for line in lines if line.startswith("+"))
            continue
        current = read_source(path)
        if current is None:
            continue
        source = current.splitlines()
        cursor = 0
        for chunk in re.split(r"^@@.*$", "\n".join(lines), flags=re.MULTILINE):
            hunk = [line for line in chunk.splitlines() if line.startswith((" ", "-", "+"))]
            if not hunk:
                continue
            old = [line[1:] for line in hunk if line[0] != "+"]
            new = [line[1:] for line in hunk if line[0] != "-"]
            index = next((i for i in range(cursor, len(source) + 1)
                          if source[i:i + len(old)] == old), None)
            if index is None:
                break
            source[index:index + len(old)] = new
            cursor = index + len(new)
        else:
            yield path, "\n".join(source)


def tool_sources(root, event):
    tool = event.get("tool_name")
    arguments = event.get("tool_input", {})
    cwd = Path(event["cwd"])
    if tool == "apply_patch":
        yield from patch_sources(root, cwd, arguments.get("command", ""))
    if tool not in {"Write", "Edit", "MultiEdit"} or "file_path" not in arguments:
        return
    path = (cwd / arguments["file_path"]).resolve()
    if not path.is_relative_to(root) or not comment_style(path):
        return
    if tool == "Write":
        yield path, arguments["content"]
        return
    source = read_source(path)
    if source is not None:
        for edit in arguments.get("edits", [arguments]):
            count = -1 if edit.get("replace_all") else 1
            source = source.replace(edit["old_string"], edit["new_string"], count)
        yield path, source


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
    violations = []
    dirty = state["dirty"]
    current = changed_paths(root, state["head"])
    for name in sorted(current | dirty.keys()):
        path = root / name
        if name in dirty:
            fingerprint, found = file_state(path, bool(comment_style(path)))
            if fingerprint == dirty[name][0]:
                continue
        else:
            found = file_state(path, collect_comments=True)[1] if comment_style(path) else Counter()
        changed = True
        try:
            latest_change = max(latest_change, path.lstat().st_mtime_ns)
        except (FileNotFoundError, NotADirectoryError):
            pass
        if found and found - original_comments(root, state, name):
            violations.append(name)
    if violations:
        return ("Remove the new or rewritten code comments in " + ", ".join(violations)
                + ". Preserve unrelated changes, then capture evidence and try finishing again.")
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


def respond(event, reason=None, context=None):
    output = {}
    if reason and event == "PreToolUse":
        output["hookSpecificOutput"] = {
            "hookEventName": event,
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    elif reason:
        output.update(decision="block", reason=reason)
    elif context:
        output["hookSpecificOutput"] = {"hookEventName": event, "additionalContext": context}
    print(json.dumps(output))


def run(event, client):
    name = event["hook_event_name"]
    cwd = Path(event["cwd"])
    root = Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve()
    git_dir = Path(os.fsdecode(git(root, "rev-parse", "--absolute-git-dir").rstrip(b"\n")))
    session = hashlib.sha256(f"{client}:{event['session_id']}".encode()).hexdigest()
    directory = git_dir / "fulldex-agent-policy"
    directory.mkdir(mode=0o700, exist_ok=True)
    state_path = directory / f"{session}.json"
    with (directory / f"{session}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if state_path.exists():
            state = json.loads(state_path.read_text())
        elif name == "Stop":
            respond(name)
            return
        else:
            state = start_state(root)
            pending = state_path.with_suffix(".tmp")
            pending.write_text(json.dumps(state))
            pending.replace(state_path)
        if name == "UserPromptSubmit":
            respond(name, context="Do not add or rewrite code comments. " + EVIDENCE_INSTRUCTIONS)
        elif name == "PreToolUse":
            for path, source in tool_sources(root, event):
                original = original_comments(root, state, str(path.relative_to(root)))
                if comments(path, source.encode()) - original:
                    respond(name, f"Remove new or rewritten code comments from {path.name} and retry the edit.")
                    return
            respond(name)
        elif name == "Stop":
            reason = review(root, state, event.get("last_assistant_message") or "")
            if reason is None:
                state_path.unlink()
            respond(name, reason)


if __name__ == "__main__":
    try:
        run(json.load(sys.stdin), sys.argv[1])
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"Fulldex hook could not validate this action: {error}", file=sys.stderr)
        sys.exit(2)
