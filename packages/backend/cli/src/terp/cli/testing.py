"""Standard project callbacks for terp.core.testing, loaded only by pytest."""

from functools import partial

import pytest


@pytest.fixture(scope="session")
def terp_app_factory():
    """Only import the application when a test requests the composed app."""
    from app.main import build

    return build


@pytest.fixture(scope="session")
def terp_migrate(pytestconfig: pytest.Config):
    """Migrate the app package at the root of the generated project."""
    from terp.migrations import upgrade

    return partial(upgrade, app_root=pytestconfig.rootpath / "app", package="app")
