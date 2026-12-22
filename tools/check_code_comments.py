import io
import re
import subprocess
import tokenize
from collections import Counter
from pathlib import Path

from agent_hook_state import changed_paths, git, respond, run_hook, session_baseline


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


def working_comments(path):
    if not path.is_symlink() and path.is_file():
        try:
            return comments(path, path.read_bytes())
        except (FileNotFoundError, NotADirectoryError):
            pass
    return Counter()


def capture_baseline(root):
    head = git(root, "rev-parse", "HEAD").decode().strip()
    dirty = {
        name: working_comments(root / name)
        for name in changed_paths(root, head)
        if comment_style(root / name)
    }
    return {"head": head, "dirty": dirty}


def original_comments(root, state, name):
    if name in state["dirty"]:
        return Counter(state["dirty"][name])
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


def review_changes(root, state):
    violations = []
    for name in sorted(changed_paths(root, state["head"]) | state["dirty"].keys()):
        path = root / name
        if not comment_style(path):
            continue
        current = working_comments(path)
        if current and current - original_comments(root, state, name):
            violations.append(name)
    if violations:
        return (
            "Remove the new or rewritten code comments in " + ", ".join(violations)
            + ". Preserve unrelated changes and try finishing again."
        )
    return None


def run(event, client):
    name = event["hook_event_name"]
    with session_baseline(event, client, "comments", capture_baseline) as (root, state, state_path):
        if state is None:
            respond(name)
        elif name == "UserPromptSubmit":
            respond(name, context="Do not add or rewrite code comments.")
        elif name == "PreToolUse":
            for path, source in tool_sources(root, event):
                original = original_comments(root, state, str(path.relative_to(root)))
                if comments(path, source.encode()) - original:
                    respond(name, f"Remove new or rewritten code comments from {path.name} and retry the edit.")
                    return
            respond(name)
        elif name == "Stop":
            reason = review_changes(root, state)
            if reason is None:
                state_path.unlink()
            respond(name, reason)


if __name__ == "__main__":
    run_hook(run)
