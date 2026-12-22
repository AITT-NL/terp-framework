"""Standard project callbacks loaded on demand by terp.core.testing."""

from functools import partial
from pathlib import Path


def app_factory():
    """Only import the application when a test requests the composed app."""
    from app.main import build

    return build


def migrate(root: Path):
    """Migrate the app package at the root of the generated project."""
    from terp.migrations import upgrade

    return partial(upgrade, app_root=root / "app", package="app")
