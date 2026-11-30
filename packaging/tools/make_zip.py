import os
import sys
import zipfile

source, target = sys.argv[1:3]
prefix = sys.argv[3] if len(sys.argv) > 3 else ""
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
    for folder, dirs, files in os.walk(source):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(folder, name)
            arc = os.path.join(prefix, os.path.relpath(path, source)).replace(os.sep, "/")
            info = zipfile.ZipInfo(arc, (2026, 1, 1, 0, 0, 0))
            info.external_attr = (0o755 if os.access(path, os.X_OK) else 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(path, "rb") as handle:
                bundle.writestr(info, handle.read())
