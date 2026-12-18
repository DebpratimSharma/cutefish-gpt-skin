#!/usr/bin/python3
"""Install or remove a separate per-user launcher for ChatGPT on Cutefish."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
SRC = PROJECT / "src"
UNITS = PROJECT / "systemd"
BASE = Path.home() / ".local/share/chatgpt-cutefish"
DESKTOP = Path.home() / ".local/share/applications/chatgpt-cutefish.desktop"
USER_UNITS = Path.home() / ".config/systemd/user"
NAMES = ("chatgpt-cutefish.path", "chatgpt-cutefish.service")
WORKER = BASE / "auto"
FILES = ("patch.py", "menu.js", "menu.py", "manage.py")
SYSTEMCTL = ["/usr/bin/systemctl", "--user"]


def put(source, dest, mode=0o600):
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        file = Path(tmp) / "install"
        shutil.copyfile(source, file)
        file.chmod(mode)
        os.replace(file, dest)


def desktop_entry():
    if any(c in str(BASE) for c in ('"', "%", "\\", "$", chr(96), "\n")):
        raise ValueError("Unsupported character in home directory")
    return f"""[Desktop Entry]
Name=ChatGPT (Cutefish)
Comment=ChatGPT with Cutefish window controls and global menus
Exec="{BASE}/launch" %U
Icon=chatgpt
Type=Application
StartupNotify=true
Categories=Utility;
"""


def check_paths():
    expected = {DESKTOP: desktop_entry().encode(), BASE / "launch": (SRC / "launch").read_bytes()}
    expected.update({USER_UNITS / name: (UNITS / name).read_bytes() for name in NAMES})
    for path in (BASE, WORKER, *expected):
        if path.is_symlink():
            raise ValueError(f"Refusing symbolic link at {path}")
        if path in expected and path.exists() and path.read_bytes() != expected[path]:
            raise ValueError(f"Found a different file at {path}. Review it before continuing.")
    if BASE.exists() and any(BASE.iterdir()) and not (WORKER / "manage.py").is_file():
        raise ValueError(f"Unrecognized existing installation at {BASE}")


def preflight():
    if sys.version_info < (3, 11):
        raise ValueError("Python 3.11 or newer is required")
    for binary in ("/usr/bin/chatgpt", "/usr/bin/node", "/usr/bin/dpkg-query"):
        if not os.access(binary, os.X_OK):
            raise ValueError(f"Missing {binary}")
    subprocess.run(
        ["/usr/bin/python3", "-I", "-c", "from gi.repository import Gio, GLib"], check=True
    )


def build_check():
    """Exercise the full build in a disposable directory without activating any user units."""
    with tempfile.TemporaryDirectory(prefix="cutefish-chatgpt-") as tmp:
        worker = Path(tmp) / "auto"
        worker.mkdir()
        for name in FILES:
            put(SRC / name, worker / name)
        subprocess.run(["/usr/bin/python3", "-IB", str(worker / "manage.py"), "check"], check=True)
    print("Compatibility check passed. The temporary build was removed.")


def install():
    check_paths()
    subprocess.run(
        [*SYSTEMCTL, "show", "--property=Version"], stdout=subprocess.DEVNULL, check=True
    )
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    WORKER.mkdir(mode=0o700, exist_ok=True)
    USER_UNITS.mkdir(parents=True, exist_ok=True)
    DESKTOP.parent.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        path = WORKER / name
        if path.is_symlink():
            raise ValueError(f"Refusing symbolic link at {path}")
        if not path.exists() or path.read_bytes() != (SRC / name).read_bytes():
            put(SRC / name, path)
    subprocess.run(["/usr/bin/python3", "-IB", str(WORKER / "manage.py"), "check"], check=True)
    put(SRC / "launch", BASE / "launch", 0o700)
    if not DESKTOP.exists():
        with DESKTOP.open("x") as out:
            out.write(desktop_entry())
    for name in NAMES:
        put(UNITS / name, USER_UNITS / name, 0o644)
    subprocess.run([*SYSTEMCTL, "daemon-reload"], check=True)
    subprocess.run([*SYSTEMCTL, "enable", "--now", *NAMES], check=True)
    subprocess.run([*SYSTEMCTL, "is-active", NAMES[0]], check=True)
    print("Ready. Fully quit ChatGPT and open ChatGPT (Cutefish).")


def uninstall():
    check_paths()
    if not (WORKER / "manage.py").is_file():
        raise ValueError("No installation found")
    existing = [name for name in NAMES if (USER_UNITS / name).exists()]
    if existing:
        subprocess.run([*SYSTEMCTL, "disable", "--now", *existing], check=True)
        for name in existing:
            (USER_UNITS / name).unlink()
        subprocess.run([*SYSTEMCTL, "daemon-reload"], check=True)
    DESKTOP.unlink(missing_ok=True)
    # Preserve unrecognized files and any builds still running.
    backup = Path(tempfile.mkdtemp(prefix="chatgpt-cutefish-removed-", dir=BASE.parent))
    BASE.rename(backup / "installation")
    print(
        f"Removed launcher and watcher. To reclaim space, delete {backup} after quitting ChatGPT."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="test compatibility without installing")
    group.add_argument("--uninstall", action="store_true", help="remove the launcher and watcher")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run as your desktop user, without sudo.")
    if args.uninstall:
        uninstall()
    else:
        preflight()
        if args.check:
            build_check()
        else:
            install()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Installation error: {exc}")
