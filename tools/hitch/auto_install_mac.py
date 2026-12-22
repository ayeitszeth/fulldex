#!/usr/bin/env python3
import argparse
import ctypes
import fcntl
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile


LABEL = "com.fulldex.auto-install"
REPOSITORY = "https://github.com/ayeitszeth/fulldex.git"
BRANCH = "fulldex-2.0"
INTERVAL = 300


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def launch_domain():
    return f"gui/{os.getuid()}"


def enable(state):
    state.mkdir(parents=True, exist_ok=True)
    script = state / "auto_install_mac.py"
    shutil.copy2(__file__, script)
    agent = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    agent.parent.mkdir(parents=True, exist_ok=True)
    service = f"{launch_domain()}/{LABEL}"
    if subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0:
        run("launchctl", "bootout", service)
    with agent.open("wb") as file:
        plistlib.dump({
            "Label": LABEL,
            "ProgramArguments": [sys.executable, str(script), "update"],
            "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
            "RunAtLoad": True,
            "StartInterval": INTERVAL,
            "Nice": 10,
            "StandardOutPath": str(state / "update.log"),
            "StandardErrorPath": str(state / "update.log"),
        }, file)
    run("launchctl", "enable", service)
    run("launchctl", "bootstrap", launch_domain(), agent)


def game_running():
    result = subprocess.run(["pgrep", "-x", "pokemon-ds-wide"], stdout=subprocess.DEVNULL)
    if result.returncode > 1:
        result.check_returncode()
    return result.returncode == 0


def swap_contents(app, staged):
    swap = ctypes.CDLL(None, use_errno=True).renamex_np
    swap.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    swap.restype = ctypes.c_int
    rename_swap = 2
    if swap(os.fsencode(app / "Contents"), os.fsencode(staged / "Contents"), rename_swap):
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno))


def update(state, app):
    stamp = state / "installed-commit"
    if game_running():
        print("Fulldex is open. Installation will retry after it quits.", flush=True)
        return

    if not app.is_dir():
        raise FileNotFoundError(app)

    checkout = state / "source"
    checkout.mkdir(exist_ok=True)
    if not (checkout / ".git").is_dir():
        run("git", "init", "-q", checkout)
    run("git", "fetch", "--quiet", "--depth=1", REPOSITORY, f"refs/heads/{BRANCH}", cwd=checkout)
    commit = run("git", "rev-parse", "FETCH_HEAD", cwd=checkout, capture_output=True, text=True).stdout.strip()
    if stamp.exists() and stamp.read_text().strip() == commit:
        return
    run("git", "checkout", "--quiet", "--detach", commit, cwd=checkout)

    with tempfile.TemporaryDirectory(prefix=".fulldex-update-", dir=app.parent) as directory:
        staged = Path(directory) / app.name
        run("cp", "-cR", app, staged)
        installer = checkout / "tools/hitch/install_mac.sh"
        run("bash", installer, staged, cwd=checkout)
        if game_running():
            print("Fulldex opened during the update. Installation will retry.", flush=True)
            return
        official = app.with_stem(f"{app.stem} (official)")
        if not official.exists():
            staged.with_name(official.name).rename(official)
        swap_contents(app, staged)
        try:
            run("codesign", "--verify", "--deep", "--strict", app)
        except subprocess.CalledProcessError:
            swap_contents(app, staged)
            raise

    stamp.write_text(f"{commit}\n")
    print(f"Installed {commit} from {BRANCH} into {app}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Install merged Fulldex builds on this Mac.")
    parser.add_argument("command", choices=["enable", "update"], help="register the login agent or check once")
    args = parser.parse_args()
    state = Path.home() / "Library/Application Support/Fulldex Auto Install"
    if args.command == "enable":
        enable(state)
        return
    state.mkdir(parents=True, exist_ok=True)
    with (state / "update.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        update(state, Path.home() / "Applications/Pokemon Fulldex.app")


if __name__ == "__main__":
    main()
