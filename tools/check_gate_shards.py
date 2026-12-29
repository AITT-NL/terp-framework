"""Require two shards of the same suite that together ran every test once.

To refresh the timing sample, include the two oldest-interpreter shards (CONTRIBUTING.md).
Keep just the slowest tests, rounded to seconds, so the file stays small as the suite grows.
"""

import argparse
import json
from collections import Counter
from pathlib import Path


def check(first: Path, second: Path) -> dict[str, float]:
    expected = json.loads((first / "collected.json").read_text(encoding="utf-8"))
    if sorted(expected) != sorted(
        json.loads((second / "collected.json").read_text(encoding="utf-8"))
    ):
        raise SystemExit("The shards collected different tests")
    if len(set(expected)) != len(expected):
        raise SystemExit("The collection contains duplicate test IDs")
    finished = []
    for directory in (first, second):
        tests = json.loads((directory / "finished.json").read_text(encoding="utf-8"))
        if not tests:
            raise SystemExit(f"No tests finished in {directory}")
        finished.extend(tests)
    counts = Counter(nodeid for nodeid, _ in finished)
    if counts != Counter(expected):
        missing = sorted(set(expected) - counts.keys())
        extra = sorted(counts.keys() - set(expected))
        repeated = sorted(test for test, count in counts.items() if count > 1)
        raise SystemExit(
            f"Expected each test once. Missing {missing}, unexpected {extra}, repeated {repeated}"
        )
    print(f"All {len(expected)} tests accounted for exactly once")
    return dict(finished)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument(
        "--timings", type=Path, nargs=3, metavar=("LOWER_1", "LOWER_2", "OUTPUT")
    )
    args = parser.parse_args()
    seconds = check(args.first, args.second)
    if args.timings:
        lower_1, lower_2, output = args.timings
        # A few parameter IDs are interpreter-specific. Verify each pair independently,
        # then weight a test by the total time spent on it across both interpreters.
        total = Counter(seconds)
        total.update(check(lower_1, lower_2))
        slowest = total.most_common(50)
        sample = {nodeid: max(1, round(duration)) for nodeid, duration in slowest}
        output.write_text(
            json.dumps(sample, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
