#!/usr/bin/python3
"""User-only ChatGPT Cutefish update and launch controller."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import patch  # noqa: E402

ROOT = HERE.parent
SOURCE = Path("/usr/lib/chatgpt")
SUMS = Path("/var/lib/dpkg/info/chatgpt.md5sums")
META = "resources/linux-package-metadata.json"
INPUTS = ("ChatGPT", patch.APP, patch.WEB, META)
OUTPUTS = ("ChatGPT", patch.APP, patch.WEB, "resources/cutefish-menu.py")
STOCK = "/usr/bin/chatgpt"


def stats(directory, files):
    result = {}
    for name in files:
        path = directory / name
        st = path.stat()
        if path.is_symlink() or not path.is_file():
            raise ValueError("Unexpected file type: " + name)
        result[name] = [st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]
    return result


def identity():
    meta = json.loads((SOURCE / META).read_text())
    if meta.get("codexAppBrand") != "chatgpt":
        raise ValueError("Unknown application package")
    version = meta["version"]
    if not re.fullmatch(r"[\w.+~-]+", version):
        raise ValueError("Unexpected version")
    return dict(
        version=version,
        package=stats(SOURCE, INPUTS),
        checksums=stats(SUMS.parent, [SUMS.name]),
        patch=stats(HERE, ("manage.py", "patch.py", "menu.js", "menu.py")),
    )


def check_package(source):
    status = subprocess.check_output(
        ["/usr/bin/dpkg-query", "-W", "-f=${Status}", "chatgpt"],
        text=True,
        timeout=8,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
    )
    if not status.endswith(" ok installed"):
        raise RuntimeError("Package installation not finished")
    # Confirm these files are from one completed Debian package, not a partial update.
    checksums = {}
    for line in SUMS.read_text().splitlines():
        md5, _, name = line.partition("  ")
        checksums[name] = md5
    for name in INPUTS:
        with (source / name).open("rb") as f:
            checksum = hashlib.file_digest(
                f, lambda: hashlib.md5(usedforsecurity=False)
            ).hexdigest()
        if checksums.get("usr/lib/chatgpt/" + name) != checksum:
            raise RuntimeError("Installed package file mismatch: " + name)


def read(filename):
    try:
        return json.loads((HERE / filename).read_text())
    except (FileNotFoundError, ValueError):
        return {}


def write(filename, data):
    with tempfile.NamedTemporaryFile(dir=HERE, mode="w", delete=False) as f:
        json.dump(data, f, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, HERE / filename)


def usable(state, key):
    if state.get("source") != key:
        return None
    name = state.get("directory", "")
    if name != "." and not re.fullmatch(r"builds/cf-[a-z0-9_]{8,}", name):
        return None
    directory = ROOT / name
    try:
        if stats(directory, OUTPUTS) == state["files"] and os.access(
            directory / "ChatGPT", os.X_OK
        ):
            return directory
    except (KeyError, OSError, ValueError):
        pass
    return None


def adopt(stage):
    # Reuse the original local installation when the full build matches it.
    import filecmp

    try:
        stats(ROOT, OUTPUTS)
        return all(filecmp.cmp(stage / f, ROOT / f, shallow=False) for f in OUTPUTS) and all(
            (ROOT / item.relative_to(stage)).is_symlink()
            and (ROOT / item.relative_to(stage)).readlink() == item.readlink()
            for folder in (stage, stage / "resources")
            for item in folder.iterdir()
            if item.is_symlink()
        )
    except (OSError, ValueError):
        return False


def clean(old, active):
    # Touch only our own retired builds, never the pre-updater install or a live process.
    if old == active or not re.fullmatch(r"builds/cf-[a-z0-9_]{8,}", old):
        return
    directory = ROOT / old
    if directory.is_symlink() or not (directory / ".cutefish-build").is_file():
        return
    for path in Path("/proc").glob("[0-9]*/exe"):
        try:
            if path.readlink().is_relative_to(directory):
                return
        except OSError:
            continue
    shutil.rmtree(directory)


def update(force=False):
    with (HERE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        key = identity()
        state = read("current.json")
        ready = usable(state, key)
        if ready and not force:
            return ready
        failure = read("failure.json")
        if not force and failure.get("source") == key and failure.get("incompatible"):
            raise patch.Incompatible(failure["error"])
        stage = None
        try:
            check_package(SOURCE)
            builds = ROOT / "builds"
            builds.mkdir(exist_ok=True, mode=0o700)
            if builds.is_symlink():
                raise ValueError("Unexpected build location")
            stage = Path(tempfile.mkdtemp(prefix="cf-", dir=builds))
            modules = patch.build(SOURCE, stage)
            directory = ROOT if not state and adopt(stage) else stage
            if directory == stage:
                (stage / ".cutefish-build").write_text(key["version"] + "\n")
            if identity() != key:
                raise RuntimeError("Package changed during rebuild")
            name = str(directory.relative_to(ROOT))
            new = dict(source=key, files=stats(directory, OUTPUTS), directory=name, modules=modules)
            # Commit only after both patched archives have passed validation.
            write("current.json", new)
            if directory == stage:
                stage = None
        except Exception as exc:
            write(
                "failure.json",
                dict(
                    source=key,
                    error=str(exc)[:300],
                    incompatible=isinstance(exc, patch.Incompatible),
                ),
            )
            raise
        finally:
            if stage is not None:
                shutil.rmtree(stage, ignore_errors=True)
        (HERE / "failure.json").unlink(missing_ok=True)
        try:
            clean(state.get("directory", ""), name)
        except OSError as error:
            print("Cleanup deferred:", error, file=sys.stderr)
        print("Cutefish patch ready for ChatGPT", key["version"], flush=True)
        return directory


def launch(args):
    if "Cutefish" in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"):
        try:
            directory = update()
            binary = str(directory / "ChatGPT")
            os.execv(binary, [binary, "--ozone-platform=x11", *args])
        except Exception as exc:
            print("Cutefish patch unavailable:", exc, file=sys.stderr)
            try:
                subprocess.Popen(
                    [
                        "/usr/bin/notify-send",
                        "ChatGPT (Cutefish)",
                        "The desktop patch could not be applied. Opening standard ChatGPT.",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                pass
    os.execv(STOCK, [STOCK, *args])


def service():
    # Dpkg replaces its files in stages. Wait for them to settle.
    for i in range(8):
        if i:
            time.sleep(4)
        if not SOURCE.exists() and not Path(STOCK).exists():
            return
        try:
            update()
            return
        except patch.Incompatible:
            raise
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
            if i == 7:
                raise


if __name__ == "__main__":
    try:
        op = sys.argv[1:2]
        if op == ["launch"]:
            launch(sys.argv[2:])
        elif op == ["watch"]:
            service()
        elif op == ["status"]:
            current = read("current.json")
            key = identity()
            selected = usable(current, key)
            print(
                "ChatGPT", key["version"], "|", "Cutefish ready" if selected else "Rebuild needed"
            )
            if not selected:
                print(read("failure.json").get("error", ""))
                sys.exit(1)
        elif op in (["check"], ["rebuild"]):
            print(update(op == ["rebuild"]))
        else:
            sys.exit("Use check, watch, launch, status or rebuild")
    except Exception as error:
        sys.exit("ChatGPT Cutefish: " + str(error))
