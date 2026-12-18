"""Optional integration check against a real Debian package in a temporary home.

Only systemctl is stubbed. No service is installed in the real desktop session.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project))
with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, HOME=temp):
    import install

    assert install.BASE.is_relative_to(temp)
    real_run = subprocess.run
    calls = []

    def run(cmd, *args, **kwargs):
        if cmd[:2] == install.SYSTEMCTL:
            calls.append(cmd[2])
            return subprocess.CompletedProcess(cmd, 0)
        return real_run(cmd, *args, **kwargs)

    with patch.object(subprocess, "run", run):
        install.preflight()
        install.install()
        current = (install.WORKER / "current.json").read_bytes()
        install.install()
        assert (install.WORKER / "current.json").read_bytes() == current
        assert os.access(install.BASE / "launch", os.X_OK)
        assert "enable" in calls
        real_run(["desktop-file-validate", str(install.DESKTOP)], check=True)
        real_run(
            ["/usr/bin/python3", "-IB", str(install.WORKER / "manage.py"), "status"], check=True
        )
        install.uninstall()
        assert "disable" in calls
        assert not install.DESKTOP.exists() and not install.BASE.exists()
        assert not list(install.USER_UNITS.iterdir())
        print("PASS install, repeat install, status and uninstall")
