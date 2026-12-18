.PHONY: test check-package

test:
	sh -n src/launch
	node --check src/menu.js
	/usr/bin/python3 -IB tests/test_project.py -v
	dbus-run-session -- /usr/bin/python3 -IB tests/menu_bus.py src/menu.py

check-package:
	/usr/bin/python3 -IB tests/local_install.py
