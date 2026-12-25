"""Linux process tree sampling. Use --require for expected comm names (15 chars)."""
import argparse
import json
import time
from pathlib import Path

PROC = Path("/proc")


def descendants(previous, processes):
    found = {p: t for p, t in previous.items() if processes.get(p, (None, None))[1] == t}
    while True:
        size = len(found)
        for p, (parent, start) in processes.items():
            if parent in found:
                found[p] = start
        if size == len(found):
            return found


def memory(data):
    fields = {k: int(v.split()[0]) for line in data.splitlines()
              for k, _, v in [line.partition(":")] if v}
    return [fields["Rss"], fields["Pss"], fields["Private_Clean"] +
            fields["Private_Dirty"] + fields.get("Private_Hugetlb", 0)]


def identity(pid):
    fields = (PROC / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
    if fields[0] == "Z":
        raise ProcessLookupError("Exited child has no address space")
    return int(fields[1]), int(fields[19])


def snapshot(previous):
    # A short-lived child can exit between enumeration and smaps. Rescan the whole tree.
    for _ in range(3):
        try:
            return read_tree(previous)
        except (FileNotFoundError, ProcessLookupError):
            continue
    return read_tree(previous)


def read_tree(previous):
    processes = {}
    for path in PROC.glob("[0-9]*"):
        try:
            processes[int(path.name)] = identity(path.name)
        except (FileNotFoundError, ProcessLookupError):
            continue
    found = descendants(previous, processes)
    rows = []
    for pid, start in sorted(found.items()):
        path = PROC / str(pid)
        name = (path / "comm").read_text().strip()
        values = memory((path / "smaps_rollup").read_text())
        if identity(pid)[1] != start:
            raise RuntimeError("PID changed during measurement")
        rows.append([pid, name, *values])
    if not rows:
        raise RuntimeError("Tree no longer present")
    return found, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--interval", type=float, default=2)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--require", action="append", default=[])
    args = parser.parse_args()
    tracked = {args.pid: identity(args.pid)[1]}
    start = time.monotonic()
    keys = ["pid", "comm", "rss_KiB", "pss_KiB", "uss_KiB"]
    for i in range(args.count):
        time.sleep(max(0, start + i * args.interval - time.monotonic()))
        tracked, rows = snapshot(tracked)
        missing = set(args.require) - {r[1] for r in rows}
        if missing:
            parser.error(f"Missing processes: {missing}")
        rows.append([0, "TOTAL", *(sum(r[j] for r in rows) for j in range(2, 5))])
        if args.json:
            print(json.dumps(dict(time=time.time(), rows=[dict(zip(keys,r)) for r in rows])), flush=True)
        else:
            for row in [keys, *rows]:
                print("{:>8} {:20} {:>12} {:>12} {:>12}".format(*row), flush=True)


if __name__ == "__main__":
    main()
