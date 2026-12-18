import json
import os
import select
import socket
import subprocess
import sys

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
REG = "com.canonical.AppMenu.Registrar"
IFACE = "com.canonical.dbusmenu"
name = dbus.service.BusName(REG, bus=bus, do_not_queue=True)
loop = GLib.MainLoop()


class FakeDesktop(dbus.service.Object):
    peer = None

    @dbus.service.method(REG, in_signature="u", out_signature="so")
    def GetMenuForWindow(self, xid):
        return self.peer or ("", "/")

    @dbus.service.method(REG, in_signature="uo", out_signature="", sender_keyword="sender")
    def RegisterWindow(self, xid, path, sender=None):
        self.peer = (sender, path)
        loop.quit()

    @dbus.service.method(REG, in_signature="u", out_signature="")
    def UnregisterWindow(self, xid):
        self.peer = None
        loop.quit()


fake = FakeDesktop(bus, "/com/canonical/AppMenu/Registrar")
sock = socket.socket(socket.AF_UNIX)
sock.connect(os.environ["DBUS_SESSION_BUS_ADDRESS"].split("unix:path=")[1].split(",")[0])
p = subprocess.Popen(
    [
        "/usr/bin/python3",
        "-I",
        "-c",
        "import os,sys,runpy;os.dup2(int(sys.argv.pop()),3);sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0])",
        sys.argv[1],
        "12345",
        str(sock.fileno()),
    ],
    pass_fds=(sock.fileno(),),
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    text=True,
)
payload = [
    dict(
        id=1,
        label="&File",
        children=[
            dict(id=2, label="New", accelerator="Ctrl+N"),
            dict(id=3, label="Flag", type="checkbox", checked=True),
            dict(id=4, type="separator"),
            dict(id=5, label="Quit", enabled=False),
        ],
    )
]
p.stdin.write(json.dumps(payload) + "\n")
p.stdin.flush()
GLib.timeout_add(4000, loop.quit)
loop.run()
assert fake.peer
assert (
    dbus.Interface(
        bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"), "org.freedesktop.DBus"
    ).GetConnectionUnixProcessID(fake.peer[0])
    == os.getpid()
)
client = dbus.Interface(bus.get_object(*fake.peer), IFACE)
rev, layout = client.GetLayout(0, -1, [])
assert layout[2][0][1]["label"] == "File"
assert layout[2][0][2][0][1]["shortcut"][0] == ["Control", "N"]
assert layout[2][0][2][1][1]["toggle-state"] == 1
assert client.GetLayout(1, 1, [])[1][2][2][1]["type"] == "separator"
assert len(client.GetGroupProperties([], [])) == 6
other = dbus.SessionBus(private=True)
try:
    dbus.Interface(other.get_object(*fake.peer), IFACE).Event(2, "clicked", dbus.Int32(0), 0)
except dbus.DBusException as e:
    assert e.get_dbus_name() == "org.freedesktop.DBus.Error.AccessDenied"
else:
    raise Exception("Non-desktop sender not rejected")
client.Event(5, "clicked", dbus.Int32(0), 0)
client.Event(2, "clicked", dbus.Int32(0), 0)
assert select.select([p.stdout], [], [], 1)[0]
assert p.stdout.readline().strip() == "2"
p.stdin.close()
loop.run()
assert fake.peer is None
assert p.wait(3) == 0
print(
    "PASS: full tree, submenu, shortcuts, checkboxes, event permissions, action selection, disabled items and shutdown"
)
