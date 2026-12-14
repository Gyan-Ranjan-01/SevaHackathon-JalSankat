"""Aggregate coded interviews. Never echo raw responses."""
import csv
import sys
from collections import Counter
from pathlib import Path


def summarize(path: Path) -> Counter:
    counts: Counter = Counter()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            group = row.get("group")
            barrier = row.get("barrier")
            understood = row.get("understood")
            if (group not in {"shadow", "comparison"} or understood not in {"yes", "no"}
                    or barrier not in {"language", "timing", "connectivity", "trust", "other", "none"}):
                raise ValueError("Unexpected code in notes")
            counts[group, barrier, understood] += 1
    return counts


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["group", "barrier", "understood", "count"])
    for key, count in sorted(summarize(Path(sys.argv[1])).items()):
        writer.writerow([*key, count])
