// Called only for normal and detached ChatGPT windows, in the main process.
function attachCutefishMenu(win, electron) {
  const {Menu, webContents, BrowserWindow} = electron;
  let timer, child, socket, last = "", nextId = 1, live = new Map();
  const keys = new WeakMap();
  function tree(items, actions, enabled = true) {
    const result = [];
    for (const item of items) {
      if (!item.visible) continue;
      if (!keys.has(item)) keys.set(item, nextId++);
      const id = keys.get(item);
      const active = enabled && item.enabled;
      const node = {id, label:item.label || "", type:item.type, enabled:active};
      if (item.submenu) node.children = tree(item.submenu.items, actions, active);
      else if (active && item.type !== 'separator') actions.set(id, item);
      if (item.type === "checkbox" || item.type === "radio") node.checked = item.checked;
      if (item.accelerator) node.accelerator = item.accelerator;
      result.push(node);
    }
    return result;
  }
  function stop() {
    clearInterval(timer);
    socket?.destroy();
    if (child && !child.stdin.destroyed) child.stdin.end();
  }
  function sync() {
    if (win.isDestroyed()) return stop();
    const menu = Menu.getApplicationMenu();
    const actions = new Map();
    const data = JSON.stringify(tree(menu?.items || [], actions));
    live = actions;
    if (data === last || data === "[]" && !last) return;
    if (!child) return;
    if (child.stdin.writable) child.stdin.write(data + "\n");
    last = data;
  }
  function connectMenu() {
    const xid = win.getNativeWindowHandle().readUInt32LE(0);
    child = require("node:child_process").spawn("/usr/bin/python3",
      ["-I", process.resourcesPath + "/cutefish-menu.py", String(xid)],
      {stdio:["pipe","pipe","inherit",socket]});
    socket.destroy();
    child.on("error", stop);
    child.on("exit", stop);
    child.stdin.on("error", stop);
    require("node:readline").createInterface({input:child.stdout}).on("line", line => {
      if (win.isDestroyed() || !/^\d+$/.test(line)) return;
      try {
        sync();
        const item = live.get(Number(line));
        if (!item || !item.visible || !item.enabled) return;
        if (BrowserWindow.getFocusedWindow() !== win) return;
        const focused = webContents.getFocusedWebContents();
        const target = focused && (focused === win.webContents || focused.hostWebContents === win.webContents)
          ? focused : win.webContents;
        Reflect.apply(item.click, item, [{triggeredByAccelerator:false}, win, target]);
      } catch (err) { console.warn("Cutefish menu action failed", err.message); }
    });
    sync();
  }
  const address = process.env.DBUS_SESSION_BUS_ADDRESS || "";
  const match = address.match(/(?:^|;)unix:path=([^,;]+)/);
  if (!match) return;
  // Cutefish matches the menu to the window via the D-Bus connection owner.
  // Open a dedicated connection here and let the helper serve it via fd 3.
  socket = require("node:net").connect(decodeURIComponent(match[1]), () => {
    socket.pause();
    try { connectMenu(); } catch (err) { stop(); console.warn("Menu bridge:",err.message); }
  });
  socket.on("error", stop);
  win.once("closed", stop);
  timer = setInterval(() => {
    try { if (!last || win.isFocused()) sync(); } catch (err) { stop(); }
  }, 450);
  timer.unref();
}
