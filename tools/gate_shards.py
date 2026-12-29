"""Split the framework's pytest collection across two CI runners, each running xdist.

The Python matrices in ci.yml and release.yml load this plugin. Test collection decides
what to run. To refresh the timing sample, see tools/check_gate_shards.py.
"""

import json
from collections import defaultdict
from pathlib import Path

import pytest

_TIMINGS = Path(__file__).with_name("gate-durations.json")


def partition(nodeids: list[str], seconds: dict[str, int]) -> set[str]:
    """Return the first half. Assign the slowest tests first to the less busy runner.

    The rest, including every new test, have equal weight and so alternate in collection
    order. Keep the order within each shard so neighbouring tests can still share fixtures.
    """
    first = set()
    difference = 0
    for nodeid in sorted(nodeids, key=lambda test: -seconds.get(test, 0)):
        weight = seconds.get(nodeid, 1)
        if difference <= 0:
            first.add(nodeid)
            difference += weight
        else:
            difference -= weight
    return first


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--gate-shard", type=int, choices=(1, 2), required=True)
    parser.addoption("--gate-results", type=Path, required=True)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Partition after pytest has applied its selectors, including 'not release_lane'."""
    nodeids = [item.nodeid for item in items]
    first = partition(nodeids, json.loads(_TIMINGS.read_text(encoding="utf-8")))
    take_first = config.option.gate_shard == 1
    other = [item for item in items if (item.nodeid in first) != take_first]
    items[:] = [item for item in items if (item.nodeid in first) == take_first]
    config.hook.pytest_deselected(items=other)

    # xdist collects on every worker and requires them to agree. Only one writes the list.
    if getattr(config, "workerinput", {}).get("workerid", "gw0") == "gw0":
        results = config.option.gate_results
        results.mkdir(parents=True, exist_ok=True)
        (results / "collected.json").write_text(json.dumps(nodeids), encoding="utf-8")


def pytest_configure(config: pytest.Config) -> None:
    if not hasattr(config, "workerinput"):
        config.pluginmanager.register(_Results(config.option.gate_results))


class _Results:
    """The controller sees the reports and one finish per test, including skips."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.seconds: dict[str, float] = defaultdict(float)
        self.finished: list[tuple[str, float]] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        self.seconds[report.nodeid] += report.duration

    def pytest_runtest_logfinish(self, nodeid: str) -> None:
        self.finished.append((nodeid, self.seconds.pop(nodeid)))

    def pytest_sessionfinish(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / "finished.json").write_text(
            json.dumps(self.finished), encoding="utf-8"
        )
