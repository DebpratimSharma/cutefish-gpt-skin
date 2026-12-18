"""Synthetic package tests. No installed ChatGPT or desktop session required."""

import hashlib
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch as mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROJECT), str(PROJECT / "src")]
import install  # noqa: E402
import manage  # noqa: E402
import patch  # noqa: E402

# Minimal, invented input shapes for the patcher's structural matches.
MAIN = b"""
function example(kind, factor) {
  switch(kind) {
    case"primary":return {titleBarStyle:"hidden",titleBarOverlay:style(factor)};
    case"detached":return {titleBarStyle:"hidden",titleBarOverlay:style(factor)};
  }
}
function setup(kind) {
  let demo=new framework.BrowserWindow({});
  this.installApplicationMenuTitleBarOverlaySync(demo,kind);
  demo.setTitleBarOverlay(style(scale));
  demo.setTitleBarOverlay(style(this.windowZooms.get(demo.id)));
  ("win32"===process.platform||"linux"===process.platform)&&demo.removeMenu(),demo.on("closed",done);
}
"""
TOOLBAR = b"""
const anchor="application-menu-content-anchor";function bar(){}
const labels=["windowsMenuBar.file","windowsMenuBar.help"];
const style="--app-shell-application-menu-height";
const widget={children:[(0,jsx.jsx)(navigation,{}),!1,(0,jsx.jsx)(bar,{})]};
"""


def archive(path, files):
    tree = {}
    body = bytearray()
    for name, data in files.items():
        folder = tree
        *parents, key = name.split("/")
        for segment in parents:
            folder = folder.setdefault(segment, {"files": {}})["files"]
        sha = hashlib.sha256(data).hexdigest()
        folder[key] = {
            "size": len(data),
            "offset": str(len(body)),
            "integrity": {
                "algorithm": "SHA256",
                "hash": sha,
                "blocks": [sha],
                "blockSize": 4194304,
            },
        }
        body.extend(data)
    header = json.dumps({"files": tree}).encode()
    count = len(header)
    header += bytes(-count % 4)
    path.write_bytes(
        struct.pack("<IIII", 4, len(header) + 8, len(header) + 4, count) + header + body
    )


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.package = self.home / "package"
        (self.package / "resources").mkdir(parents=True)
        self.root = self.home / "local"
        worker = self.root / "auto"
        worker.mkdir(parents=True)
        for name in install.FILES:
            (worker / name).write_bytes((PROJECT / "src" / name).read_bytes())
        changes = mock.multiple(
            manage, SOURCE=self.package, ROOT=self.root, HERE=worker, SUMS=self.home / "sums"
        )
        changes.start()
        self.addCleanup(changes.stop)
        # Use real Node syntax checking, simulating only dpkg-query's result.
        dpkg = mock("manage.subprocess.check_output", return_value="install ok installed")
        dpkg.start()
        self.addCleanup(dpkg.stop)
        self.release("1")

    def release(self, version, web=TOOLBAR):
        (self.package / manage.META).write_text(
            json.dumps({"codexAppBrand": "chatgpt", "version": version})
        )
        binary = self.package / "ChatGPT"
        binary.write_text("inert test file")
        binary.chmod(0o700)
        name = f".vite/build/window-{version}.js"
        archive(
            self.package / patch.APP,
            {
                name: MAIN.replace(b"style(", b"theme" + version.encode() + b"("),
                name + ".owl-cjs-cache": b"fixture",
                ".owl-cjs-cache.json": json.dumps({name: "example"}).encode(),
            },
        )
        archive(self.package / patch.WEB, {f"webview/assets/example-{version}.js": web})
        records = []
        for relative in manage.INPUTS:
            data = (self.package / relative).read_bytes()
            md5 = hashlib.md5(data, usedforsecurity=False).hexdigest()
            records.append(f"{md5}  usr/lib/chatgpt/{relative}\n")
        manage.SUMS.write_text("".join(records))

    def test_upgrade_and_cache(self):
        first = manage.update()
        self.assertEqual(first, manage.update())
        self.release("2", TOOLBAR.replace(b"bar,", b"other,").replace(b"bar()", b"other()"))
        second = manage.update()
        self.assertNotEqual(first, second)
        self.assertEqual(manage.read("current.json")["source"]["version"], "2")
        with (second / patch.APP).open("rb") as f:
            _, _, header = patch.read_header(f)
            self.assertNotIn(".vite/build/window-2.js.owl-cjs-cache", dict(patch.files(header)))
        self.assertTrue((second / patch.WEB).is_file())
        self.assertFalse((second / patch.WEB).is_symlink())

    def test_bad_upgrade_falls_back_and_recovers(self):
        first = manage.update()
        self.release("2", b"/* unrelated UI */")
        with self.assertRaisesRegex(patch.Incompatible, "Expected one module"):
            manage.update()
        self.assertTrue(manage.read("failure.json")["incompatible"])
        with (
            mock.dict(os.environ, XDG_CURRENT_DESKTOP="Cutefish"),
            mock("os.execv") as execute,
            mock("subprocess.Popen"),
        ):
            manage.launch(["example://file"])
        execute.assert_called_once_with(manage.STOCK, [manage.STOCK, "example://file"])
        self.assertTrue(first.is_dir())
        self.assertEqual(manage.read("current.json")["source"]["version"], "1")
        self.release("3")
        self.assertNotEqual(manage.update(), first)
        self.assertFalse((manage.HERE / "failure.json").exists())

    def test_incomplete_package(self):
        (self.package / patch.WEB).write_bytes(b"partial write")
        with self.assertRaisesRegex(RuntimeError, "file mismatch"):
            manage.update()
        self.assertFalse((manage.HERE / "current.json").exists())

    def test_duplicate_match_rejected(self):
        with self.assertRaises(patch.Incompatible):
            patch.patch_main(MAIN + MAIN)

    def test_toolbar_keeps_navigation(self):
        changed = patch.patch_toolbar(TOOLBAR)
        self.assertEqual(len(changed), len(TOOLBAR))
        self.assertIn(b"(navigation,{})", changed)
        self.assertNotIn(b"(bar,{})", changed)

    def test_double_patch_rejected(self):
        updated = patch.patch_main(MAIN)
        self.assertEqual(updated.count(b'titleBarStyle:"default"'), 2)
        self.assertIn(b"attachCutefishMenu(demo,framework)", updated)
        with self.assertRaises(patch.Incompatible):
            patch.patch_main(updated)

    def test_foreign_desktop_entry(self):
        desktop = self.home / "foreign.desktop"
        desktop.write_text("unrelated entry")
        with mock.multiple(
            install,
            DESKTOP=desktop,
            BASE=self.root,
            WORKER=manage.HERE,
            USER_UNITS=self.home / "units",
        ):
            with self.assertRaisesRegex(ValueError, "different file"):
                install.check_paths()

    def test_non_cutefish_launch(self):
        with mock.dict(os.environ, XDG_CURRENT_DESKTOP="other"), mock("os.execv") as execute:
            manage.launch([])
        execute.assert_called_once_with(manage.STOCK, [manage.STOCK])


if __name__ == "__main__":
    unittest.main()
