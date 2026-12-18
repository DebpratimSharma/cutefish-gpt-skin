"""Adapt the installed Linux ChatGPT package to Cutefish without editing /usr."""

import hashlib
import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
IDENT = r"[a-zA-Z_$][\w$]*"
APP = "resources/app.asar"
WEB = "resources/webview.asar"


class Incompatible(ValueError):
    pass


def require(value, detail):
    if not value:
        raise Incompatible(detail)


def one(pattern, text, label):
    matches = list(re.finditer(pattern, text))
    require(len(matches) == 1, f"Expected one {label}, got {len(matches)}")
    return matches[0]


def syntax(code, mode):
    # Parse only. Never execute the app or its renderer in the watcher.
    result = subprocess.run(
        ["/usr/bin/node", "--check", "--input-type=" + mode],
        input=code,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
        env={"PATH": "/usr/bin:/bin"},
    )
    require(result.returncode == 0, f"JavaScript validation failed ({mode})")


def patch_main(src):
    s = src.decode("utf-8")
    require("attachCutefishMenu" not in s, "Unexpected double patch")
    overlays = list(
        re.finditer(r'titleBarStyle:"hidden",titleBarOverlay:(' + IDENT + r")\(" + IDENT + r"\)", s)
    )
    require(
        len(overlays) == 2 and overlays[0][1] == overlays[1][1], "Window overlay options changed"
    )
    for m, kind in zip(overlays, ("primary", "detached")):
        require(
            s.rfind('case"', 0, m.start()) == s.rfind(f'case"{kind}":', 0, m.start()) >= 0,
            f"Unexpected {kind} window options",
        )
    overlay = re.escape(overlays[0][1])
    for m in reversed(overlays):
        s = s[: m.start()] + 'titleBarStyle:"default"' + s[m.end() :]
    require(s.count(".setTitleBarOverlay(") == 2, "Title bar update code changed")
    for arg in (IDENT, r"this\.windowZooms\.get\(" + IDENT + r"\.id\)"):
        m = one(
            r"(?<![\w$.])" + IDENT + r"\.setTitleBarOverlay\(" + overlay + r"\(" + arg + r"\)\)",
            s,
            "overlay update",
        )
        s = s[: m.start()] + "void 0" + s[m.end() :]
    sync = one(
        r"this\.installApplicationMenuTitleBarOverlaySync\((" + IDENT + "),(" + IDENT + r")\)",
        s,
        "window menu binding",
    )
    window, appearance = sync.groups()
    w = re.escape(window)
    ctor = one(
        r"(?<![\w$])" + w + r"=new (" + IDENT + r")\.BrowserWindow\(",
        s[max(0, sync.start() - 14000) : sync.start()],
        "window constructor",
    )
    electron = ctor[1]
    match = one(
        r'\("win32"===process\.platform\|\|"linux"===process\.platform\)&&'
        + w
        + r"\.removeMenu\(\),(?="
        + w
        + r'\.on\("closed",)',
        s,
        "Linux menu removal",
    )
    require(0 < match.start() - sync.start() < 5000, "Unexpected window menu location")
    hook = f'("primary"==={appearance}||"detached"==={appearance})&&attachCutefishMenu({window},{electron}),'
    s = s[: match.end()] + hook + s[match.end() :]
    result = s.encode() + b"\n;" + (HERE / "menu.js").read_bytes() + b"\n"
    syntax(result, "commonjs")
    return result


def patch_toolbar(src):
    s = src.decode("utf-8")
    menu = one(
        r'="application-menu-content-anchor";function (' + IDENT + r")\(\)", s, "toolbar menu"
    )[1]
    require("windowsMenuBar.file" in s and "windowsMenuBar.help" in s, "Toolbar labels changed")
    # Keep the first sibling (navigation). Remove only the identified menu component.
    pattern = (
        r"children:\[\(0,(" + IDENT + r")\.jsx\)\((" + IDENT + r"),\{\}\),!1,"
        r"(\(0,\1\.jsx\)\(" + re.escape(menu) + r",\{\}\))\]"
    )
    m = one(pattern, s, "toolbar menu mount")
    require(
        m[2] != menu
        and "--app-shell-application-menu-height" in s[max(0, m.start() - 800) : m.start()],
        "Unexpected toolbar context",
    )
    updated = (s[: m.start(3)] + "null]".ljust(len(m[3]) + 1) + s[m.end() :]).encode()
    require(len(updated) == len(src), "Renderer module size changed")
    syntax(updated, "module")
    return updated


def read_header(f):
    magic, size, inner, count = struct.unpack("<IIII", f.read(16))
    require(
        magic == 4 and count <= size - 8 and size <= 64 * 1024 * 1024 and inner == size - 4,
        "Unsupported ASAR format",
    )
    raw = f.read(count)
    return size + 8, raw, json.loads(raw)


def files(tree, prefix=""):
    for key, entry in tree["files"].items():
        if "files" in entry:
            yield from files(entry, prefix + key + "/")
        elif "offset" in entry:
            yield prefix + key, entry


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hashes(data, info):
    step = info["blockSize"]
    require(info["algorithm"] == "SHA256" and step > 0, "Unknown integrity format")
    return dict(
        hash=digest(data), blocks=[digest(data[i : i + step]) for i in range(0, len(data), step)]
    )


def verify(entry, data):
    info = entry["integrity"]
    require(
        len(data) == entry["size"] and all(info[k] == v for k, v in hashes(data, info).items()),
        "ASAR integrity mismatch",
    )


def locate(f, start, tree, prefix, marker):
    hits = []
    for name, entry in files(tree):
        if not name.startswith(prefix) or not name.endswith(".js"):
            continue
        f.seek(start + int(entry["offset"]))
        data = f.read(entry["size"])
        if marker in data:
            verify(entry, data)
            hits.append((name, entry, data))
    require(len(hits) == 1, f"Expected one module containing {marker.decode()}, got {len(hits)}")
    return hits[0]


def main_archive(src, dest):
    with src.open("rb") as f:
        start, _, tree = read_header(f)
        name, entry, code = locate(
            f, start, tree, ".vite/build/", b"this.installApplicationMenuTitleBarOverlaySync("
        )
        f.seek(start)
        body = bytearray(f.read())

    def replace(item, data):
        item.update(size=len(data), offset=str(len(body)))
        item["integrity"].update(hashes(data, item["integrity"]))
        body.extend(data)

    replace(entry, patch_main(code))
    root = tree["files"]
    build = root[".vite"]["files"]["build"]["files"]
    cached = name.removeprefix(".vite/build/") + ".owl-cjs-cache"
    require("/" not in cached, "Unexpected bootstrap layout")
    if ".owl-cjs-cache.json" in root:
        manifest = root[".owl-cjs-cache.json"]
        i = int(manifest["offset"])
        contents = body[i : i + manifest["size"]]
        verify(manifest, contents)
        mapping = json.loads(contents)
        require(
            isinstance(mapping, dict) and ((cached in build) == (name in mapping)),
            "Unknown JS cache",
        )
        if cached in build:
            del build[cached], mapping[name]
            replace(manifest, json.dumps(mapping, separators=(",", ":")).encode())
    else:
        require(cached not in build, "Missing JS cache manifest")
    raw = json.dumps(tree, separators=(",", ":"), ensure_ascii=False).encode()
    n = len(raw)
    raw += bytes(-n % 4)
    with dest.open("xb") as f:
        f.write(struct.pack("<IIII", 4, len(raw) + 8, len(raw) + 4, n))
        f.write(raw)
        f.write(body)
    return name


def web_archive(src, dest):
    # ChatGPT checks lstat().isFile(), so this archive must be a regular file.
    shutil.copyfile(src, dest)
    with dest.open("r+b") as f:
        start, header, tree = read_header(f)
        name, entry, code = locate(
            f, start, tree, "webview/assets/", b'="application-menu-content-anchor";function '
        )
        result = patch_toolbar(code)
        info = entry["integrity"]
        old = [info["hash"], *info["blocks"]]
        new = hashes(result, info)
        for a, b in set(zip(old, [new["hash"], *new["blocks"]])):
            if a != b:
                require(header.count(a.encode()) == old.count(a), "Ambiguous module checksum")
                header = header.replace(a.encode(), b.encode())
        f.seek(start + int(entry["offset"]))
        f.write(result)
        f.seek(16)
        f.write(header)
    return name


def check_archive(path, name):
    with path.open("rb") as f:
        start, _, tree = read_header(f)
        entry = tree
        for key in name.split("/"):
            entry = entry["files"][key]
        f.seek(start + int(entry["offset"]))
        verify(entry, f.read(entry["size"]))


def build(source, dest):
    (dest / "resources").mkdir()
    for folder in (source, source / "resources"):
        for item in folder.iterdir():
            if item.name in ("ChatGPT", "resources", "app.asar", "webview.asar", "codex-launcher"):
                continue
            (dest / item.relative_to(source)).symlink_to(item)
    main = main_archive(source / APP, dest / APP)
    web = web_archive(source / WEB, dest / WEB)
    check_archive(dest / APP, main)
    check_archive(dest / WEB, web)
    shutil.copy2(source / "ChatGPT", dest / "ChatGPT")
    shutil.copyfile(HERE / "menu.py", dest / "resources/cutefish-menu.py")
    return dict(main=main, web=web)
