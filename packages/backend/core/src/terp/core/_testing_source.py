"""Source files for tests that inspect a project during mutation testing."""

import os
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def terp_source_root(pytestconfig: pytest.Config) -> Path:
    """Root for reading project source. Import application code normally to test its behaviour."""
    snapshot = os.environ.get("TERP_MUTATION_SOURCE_ROOT")
    return Path(snapshot) if snapshot else pytestconfig.rootpath
