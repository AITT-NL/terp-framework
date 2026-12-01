"""Pytest options and fixture for ORM write reporting and validation."""

from collections.abc import Iterator
from contextlib import ExitStack

import pytest

from terp.core._commit_validation import commit_validation


_WRITE_REPORT_FLAG = "--terp-report-writes"
_WRITE_VALIDATION_FLAG = "--terp-validate-writes"


def add_write_options(parser: pytest.Parser) -> None:
    parser.addoption(
        _WRITE_REPORT_FLAG, action="store_true",
        help="Report committed ORM changes by test. Permits mismatches unless --terp-validate-writes is also set.",
    )
    parser.addoption(
        _WRITE_VALIDATION_FLAG, action="store_true",
        help="Refuse ORM commits with changes outside an accepted service or infrastructure write.",
    )


def pytest_configure(config: pytest.Config) -> None:
    report_only = config.getoption(_WRITE_REPORT_FLAG)
    overrides = ExitStack()
    config.add_cleanup(overrides.close)
    mode = "report" if report_only and not config.getoption(_WRITE_VALIDATION_FLAG) else "refuse"
    overrides.enter_context(commit_validation.pytest_mode(mode))
    if report_only:
        from terp.core._write_report import WriteReport

        report = WriteReport()
        config.pluginmanager.register(report)
        config.add_cleanup(report.close)


@pytest.fixture
def terp_validate_writes() -> Iterator[None]:
    """Require refusal in this test and its dependent fixtures, even in a reporting run."""
    with commit_validation.pytest_mode("refuse"):
        yield
