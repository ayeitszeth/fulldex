import fcntl
import hashlib
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL)


def changed_paths(root, head):
    tracked = git(root, "diff", "--name-only", "-z", "--no-renames", head, "--")
    untracked = git(root, "ls-files", "-z", "--others", "--exclude-standard")
    return {os.fsdecode(name) for name in (tracked + untracked).split(b"\0") if name}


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


@contextmanager
def session_baseline(event, client, rule, capture):
    cwd = Path(event["cwd"])
    root = Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve()
    git_dir = Path(os.fsdecode(git(root, "rev-parse", "--absolute-git-dir").rstrip(b"\n")))
    session = hashlib.sha256(f"{client}:{event['session_id']}".encode()).hexdigest()
    directory = git_dir / "fulldex-agent-hooks"
    directory.mkdir(mode=0o700, exist_ok=True)
    state_path = directory / f"{rule}-{session}.json"
    with state_path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if state_path.exists():
            state = json.loads(state_path.read_text())
        elif event["hook_event_name"] == "Stop":
            state = None
        else:
            state = capture(root)
            pending = state_path.with_suffix(".tmp")
            pending.write_text(json.dumps(state))
            pending.replace(state_path)
        yield root, state, state_path


def run_hook(handler):
    try:
        handler(json.load(sys.stdin), sys.argv[1])
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"Fulldex hook could not validate this action: {error}", file=sys.stderr)
        sys.exit(2)
