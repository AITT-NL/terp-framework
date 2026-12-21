"""Supply the project callbacks for terp.core.testing. Only request tests need them."""

from functools import partial
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def terp_app_factory():
    from app.main import build

    return build


@pytest.fixture(scope="session")
def terp_migrate():
    from terp.migrations import upgrade

    return partial(upgrade, app_root=Path(__file__).resolve().parents[1] / "app", package="app")
