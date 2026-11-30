import os
import tempfile

if not os.environ.get("AF_TEST_REAL"):
    _home = tempfile.mkdtemp(prefix="afp-test-")
    os.environ["HOME"] = _home
    os.environ["AF_DATA"] = os.path.join(_home, "share")
    os.environ["AF_CACHE"] = os.path.join(_home, "cache")
