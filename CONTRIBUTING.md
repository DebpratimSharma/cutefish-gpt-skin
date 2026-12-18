# Contributing

## Reproduce an issue

Include your Cutefish version, the output of `dpkg-query -W chatgpt`, the session type, steps to reproduce, and which launcher was active. For global menu problems, say whether the panel labels appear, whether a dropdown opens, and whether a selected action reaches the app.

Share only the specific error after redacting private information. Keep profile data, account identifiers, chat transcripts, complete logs, credentials, app archives and vendor binaries out of issues and pull requests. For sensitive defects, contact the maintainer privately before sharing details.

## Development checks

Use Python 3.11+, Node.js, Make, `dbus-run-session`, `python3-dbus` and `python3-gi`. The unit tests generate tiny ASAR fixtures locally. The D-Bus test uses a private registrar and verifies ownership, menu structure, click delivery and access checks.

```sh
make test
```

On a supported machine with ChatGPT installed, `make check-package` builds from the installed package, checks repeat installation, validates the desktop entry and exercises removal in a temporary home. It needs `desktop-file-utils`. The test replaces systemctl calls with a recorder so your running services stay untouched.

For manual testing, use a disposable desktop account. Check that the sign-in screen or chat renders, left-side controls work, File/Edit/View/Help appear once in the panel, and a harmless menu action works. Repeat after a full quit and relaunch. Check the original launcher as well.

## Code map

- `install.py` manages the separate launcher, local files and user units.
- `src/manage.py` serializes rebuilds, checks package consistency and selects a build. The Debian checksums detect partial upgrades. The installation relies on the system package manager for package trust.
- `src/patch.py` locates the relevant modules by structure, requests native decorations, attaches the menu bridge and removes the duplicate menu component. Keep matching strict. Reject ambiguous layouts and add synthetic regression cases.
- `src/menu.js` opens a dedicated bus connection from the window process so that Cutefish can associate the menu with the correct process. The helper in `src/menu.py` serves this connection on file descriptor 3. It accepts requests only from the current menu registrar. A private pipe carries menu entries and action IDs.
- `systemd/` contains the login check and update watcher.

Keep changes focused, explain which versions you tested and describe any visible differences. Please submit only code you can share under the project's MIT license.
