import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "player"))
from requirements_check import check


def measure(action, repeats):
    samples = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        action()
        samples.append((time.perf_counter_ns() - start) / 1_000_000)
    return statistics.median(samples), statistics.quantiles(samples, n=20)[-1], max(samples)


with tempfile.TemporaryDirectory(prefix="af-health-bench-") as directory:
    data = Path(directory)
    folder = [sys.argv[1] if len(sys.argv) > 1 else directory]
    first = measure(lambda: check(data, folder, force=True), 30)
    cached = measure(lambda: check(data, folder), 1000)
    for label, (median, p95, maximum) in (("Full", first), ("Cached", cached)):
        print(f"{label}: median {median:.3f} ms, p95 {p95:.3f} ms, max {maximum:.3f} ms")
