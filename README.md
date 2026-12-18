# Cutefish GPT Skin

Put ChatGPT’s window controls on the left and its menus in the Cutefish panel. This unofficial Linux integration adds a separate **ChatGPT (Cutefish)** launcher and keeps the original launcher available.

| In the Cutefish panel | In the ChatGPT window |
| --- | --- |
| **ChatGPT  File  Edit  View  Help** | Native title bar, sidebar toggle, back and forward buttons |

The patch removes the duplicate menu row inside the window. The in-window Alt and F10 menu shortcuts go away with it. The patcher watches for package updates and rebuilds the local copy when it recognizes the new layout.

## Before you install

Tested with **Cutefish 1.0** on Wayland with XWayland and the **ChatGPT 26.1215.40051** Debian package. Other builds may use a different application layout. Flatpak, Snap and AppImage installations are outside the current scope.

- Install ChatGPT separately. The patch expects the `chatgpt` Debian package at `/usr/lib/chatgpt`, its dpkg checksums and the `/usr/bin/chatgpt` command.
- Use a Cutefish session with the global menu service, a systemd user manager and a session bus with a Unix socket path.
- Use Python 3.11 or later at `/usr/bin/python3`, PyGObject with GIO, Node.js at `/usr/bin/node` and `notify-send`. On Debian the relevant package names are `python3`, `python3-gi`, `gir1.2-glib-2.0`, `nodejs` and `libnotify-bin`.
- Allow about 2 GiB of free space for a rebuild. The tested local copy uses about 777 MiB.

**Review the code before running it.** This tool changes a local copy of the desktop application. Its JavaScript runs in the app’s main process and both launchers use your normal profile. The project distributes only the patcher and supporting files. It is independent of OpenAI and the Cutefish project.

## Install

[Download the source ZIP](https://github.com/DebpratimSharma/cutefish-gpt-skin/archive/refs/heads/main.zip) and extract it, or clone the repository.

```sh
git clone https://github.com/DebpratimSharma/cutefish-gpt-skin.git
cd cutefish-gpt-skin
```

From the project root, run the following as your normal desktop user. The optional first command builds in a temporary directory and leaves your desktop unchanged.

```sh
/usr/bin/python3 -IB install.py --check
/usr/bin/python3 -IB install.py
```

Fully quit ChatGPT with **Ctrl+Q**, then choose **ChatGPT (Cutefish)** in the application launcher. If ChatGPT is already running, it may receive the launch request and keep the previous interface.

To switch back, fully quit the app and open **ChatGPT**. No profile migration is needed.

## Updates

The installer puts the local copy in `~/.local/share/chatgpt-cutefish`, adds a desktop entry in `~/.local/share/applications` and installs two systemd user units. They check at login and watch package files for changes. The launcher checks again on startup. These checks never download an update or modify the installed package.

After a package update, quit and reopen **ChatGPT (Cutefish)**. The patcher checks the package files, locates matching modules and verifies the edited archives and JavaScript syntax before selecting a build. If the layout is incompatible, the launcher requests a desktop notification and opens standard ChatGPT. A successful build cannot guarantee every runtime behavior on a new release.

To update the patcher itself, review the new source and rerun the installer. If the launcher or service files differ, review them and uninstall with the original checkout first.

## Troubleshooting

```sh
systemctl --user status chatgpt-cutefish.path
/usr/bin/python3 -IB "$HOME/.local/share/chatgpt-cutefish/auto/manage.py" status
journalctl --user -u chatgpt-cutefish.service -n 25
```

The path unit should be active and waiting. The service exits after each check. If a package upgrade was interrupted, finish it before retrying the build.

```sh
/usr/bin/python3 -IB "$HOME/.local/share/chatgpt-cutefish/auto/manage.py" rebuild
```

If the menus are missing, check that the Cutefish global menu service is running and that the original app was fully closed. For a runtime issue, switch to the original launcher and [report a minimal reproduction](CONTRIBUTING.md).

## Uninstall

Quit the app, then run this command from the same checkout.

```sh
/usr/bin/python3 -IB install.py --uninstall
```

This disables the watcher, removes its units and desktop entry, and moves the local build into a recovery folder. Review the printed path and delete that folder when you no longer need it. Your original package and shared profile stay in place.

## Development

Run `make test` for synthetic package tests and a private D-Bus menu test. No ChatGPT installation is needed for those checks. See [CONTRIBUTING.md](CONTRIBUTING.md) for the local package test and implementation notes.

## License

[MIT](LICENSE) covers the integration code in this repository. ChatGPT and its assets are separate and are excluded from this distribution.
