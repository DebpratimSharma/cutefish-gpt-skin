"""Serve ChatGPT menus on a dedicated D-Bus connection opened by the window process."""

import json
import os
import sys

from gi.repository import Gio, GLib

REG = "com.canonical.AppMenu.Registrar"
REG_PATH = "/com/canonical/AppMenu/Registrar"
IFACE = "com.canonical.dbusmenu"
PATH = "/com/openai/CutefishMenu"
V = GLib.Variant
loop = GLib.MainLoop()
xid = int(sys.argv[1])
# FD 3 is a fresh connection used exclusively by this window's menu.
sock = Gio.Socket.new_from_fd(3)
stream = Gio.UnixConnection(socket=sock)
flags = Gio.DBusConnectionFlags
bus = Gio.DBusConnection.new_sync(
    stream, None, flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None
)
bus.set_exit_on_close(False)
bus.connect("closed", lambda *_: loop.quit())


def props(node):
    if node.get("type") == "separator":
        return {"type": V("s", "separator")}
    text = node.get("label", "").replace("&&", "\0").replace("&", "").replace("\0", "&")
    p = {
        "label": V("s", text.replace("_", "__")),
        "enabled": V("b", node.get("enabled", True)),
        "visible": V("b", True),
    }
    if "children" in node:
        p["children-display"] = V("s", "submenu")
    if "checked" in node:
        p["toggle-type"] = V("s", "radio" if node["type"] == "radio" else "checkmark")
        p["toggle-state"] = V("i", int(node["checked"]))
    if node.get("accelerator"):
        mapping = {
            "ctrl": "Control",
            "cmdorctrl": "Control",
            "commandorcontrol": "Control",
            "cmd": "Super",
            "command": "Super",
            "option": "Alt",
            "plus": "plus",
        }
        p["shortcut"] = V(
            "aas", [[mapping.get(k.lower(), k) for k in node["accelerator"].split("+")]]
        )
    return p


methods = {
    "GetLayout": (["i", "i", "as"], ["u", "(ia{sv}av)"]),
    "GetGroupProperties": (["ai", "as"], ["a(ia{sv})"]),
    "GetProperty": (["i", "s"], ["v"]),
    "Event": (["i", "s", "v", "u"], []),
    "EventGroup": (["a(isvu)"], ["ai"]),
    "AboutToShow": (["i"], ["b"]),
    "AboutToShowGroup": (["ai"], ["ai", "ai"]),
}
xml = f'<node><interface name="{IFACE}">'
for name, (inputs, outputs) in methods.items():
    xml += f'<method name="{name}">'
    for direction, types in [("in", inputs), ("out", outputs)]:
        xml += "".join(f'<arg type="{t}" direction="{direction}"/>' for t in types)
    xml += "</method>"
xml += '<signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal></interface></node>'
spec = Gio.DBusNodeInfo.new_for_xml(xml)


class Menu:
    owner = None
    registered = False
    revision = 0
    nodes = {}

    def registrar(self, method, args):
        return bus.call_sync(
            self.owner, REG_PATH, REG, method, args, None, Gio.DBusCallFlags.NONE, 2000, None
        ).unpack()

    def register(self):
        if self.owner and self.nodes and not self.registered:
            current, _ = self.registrar("GetMenuForWindow", V("(u)", (xid,)))
            if not current:
                self.registrar("RegisterWindow", V("(uo)", (xid, PATH)))
                self.registered = True

    def changed(self, conn, name, owner=None):
        self.registered = False
        self.owner = owner
        self.register()

    def update(self, children):
        nodes = {}

        def insert(node):
            nodes[node["id"]] = (props(node), [insert(i) for i in node.get("children", [])])
            return node["id"]

        insert({"id": 0, "children": children})
        self.nodes = nodes
        self.revision += 1
        self.register()
        bus.emit_signal(None, PATH, IFACE, "LayoutUpdated", V("(ui)", (self.revision, 0)))

    def layout(self, i, depth):
        p, children = self.nodes[i]
        rows = [V("(ia{sv}av)", self.layout(c, depth - 1)) for c in children] if depth else []
        return (i, p, rows)

    def event(self, i, kind, data, stamp):
        if kind == "clicked" and i in self.nodes:
            props, children = self.nodes[i]
            if not children and "enabled" in props and props["enabled"].get_boolean():
                print(int(i), flush=True)

    def handle(self, method, args):
        if method == "GetLayout":
            return self.revision, self.layout(args[0], args[1])
        if method == "GetGroupProperties":
            return ([(i, self.nodes[i][0]) for i in (args[0] or self.nodes) if i in self.nodes],)
        if method == "GetProperty":
            return (self.nodes[args[0]][0][args[1]],)
        if method == "Event":
            self.event(*args)
            return ()
        if method == "EventGroup":
            for event in args[0]:
                self.event(*event)
            return ([],)
        if method == "AboutToShow":
            return (False,)
        if method == "AboutToShowGroup":
            return [], []

    def call(self, conn, sender, path, iface, method, params, reply):
        if not self.owner or sender != self.owner:
            reply.return_dbus_error(
                "org.freedesktop.DBus.Error.AccessDenied", "Desktop menu service only"
            )
            return
        try:
            result = self.handle(method, params.unpack())
            reply.return_value(V("(" + "".join(methods[method][1]) + ")", result))
        except (KeyError, ValueError, TypeError):
            reply.return_dbus_error("org.freedesktop.DBus.Error.InvalidArgs", "Invalid menu item")


menu = Menu()
bus.register_object(PATH, spec.interfaces[0], menu.call, None, None)
watch = Gio.bus_watch_name_on_connection(
    bus, REG, Gio.BusNameWatcherFlags.NONE, menu.changed, menu.changed
)
buffer = bytearray()


def receive(fd, condition):
    data = os.read(fd, 65536)
    if not data:
        loop.quit()
        return False
    buffer.extend(data)
    while b"\n" in buffer:
        line, _, rest = buffer.partition(b"\n")
        buffer[:] = rest
        menu.update(json.loads(line))
    return True


GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, receive)
try:
    loop.run()
finally:
    if menu.registered and not bus.is_closed():
        if menu.registrar("GetMenuForWindow", V("(u)", (xid,)))[0] == bus.get_unique_name():
            menu.registrar("UnregisterWindow", V("(u)", (xid,)))
