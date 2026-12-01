import os
import subprocess
import tempfile
from pathlib import Path

import pytest

os.environ["AF_NO_SYSTEM_SERVICES"] = "1"

if not os.environ.get("AF_TEST_REAL"):
    _home = tempfile.mkdtemp(prefix="afp-test-")
    os.environ["HOME"] = _home
    os.environ["AF_DATA"] = os.path.join(_home, "share")
    os.environ["AF_CACHE"] = os.path.join(_home, "cache")


@pytest.fixture(autouse=True)
def forbid_systemctl(monkeypatch):
    run = subprocess.Popen

    def guarded_popen(args, *positional, **kwargs):
        executable = kwargs.get("executable") or (args[0] if isinstance(args, (list, tuple)) else args)
        if Path(os.fsdecode(executable)).name == "systemctl":
            pytest.fail("Tests must not invoke systemctl")
        return run(args, *positional, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", guarded_popen)
