"""Source files for tests that inspect a project during mutation testing."""

from pathlib import Path

import pytest


def add_source_option(parser: pytest.Parser) -> None:
    parser.addoption("--terp-source-root", type=Path, help="Pristine project snapshot for source inspection")


@pytest.fixture(scope="session")
def terp_source_root(pytestconfig: pytest.Config) -> Path:
    """Root for reading project source. Import application code normally to test its behaviour."""
    return pytestconfig.getoption("--terp-source-root") or pytestconfig.rootpath
