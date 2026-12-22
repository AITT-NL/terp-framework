"""Opt-in app reuse for the pytest plugin. No process-global fixture cache."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from copy import deepcopy
from functools import cache
from importlib.metadata import entry_points
from typing import Any

import pytest
from fastapi import FastAPI


def _project_default(name: str) -> Callable[..., Any]:
    """Resolve standard-layout callbacks only when the project did not override them."""
    providers = entry_points(group="terp.testing", name=name)
    if len(providers) != 1:
        raise pytest.UsageError(
            f"Expected one {name} provider, found {len(providers)}. Install terp-cli "
            f'or define {name} with @pytest.fixture(scope="session") in conftest.py.'
        )
    return providers[name].load()


@pytest.fixture(scope="session")
def terp_app_factory():
    return _project_default("terp_app_factory")()


@pytest.fixture(scope="session")
def terp_migrate(pytestconfig: pytest.Config):
    return _project_default("terp_migrate")(pytestconfig.rootpath)


@pytest.fixture(scope="session")
def _terp_app_session():
    """Each app factory gets one build in this worker, even with multiple conftests."""
    from terp.core.runtime import capture_runtimes, reset_runtimes, restore_runtimes

    @cache
    def compose(factory: Callable[[], FastAPI]) -> tuple[FastAPI, dict[str, Any]]:
        previous = capture_runtimes()
        try:
            reset_runtimes()
            application = factory()
            return application, capture_runtimes()
        finally:
            restore_runtimes(previous)

    return compose


@pytest.fixture
def terp_app(
    _terp_app_session, terp_app_factory, terp_db_engine, terp_runtime_isolation
) -> Iterator[FastAPI]:
    """Use a fresh database and restore the app's runtime after strict isolation.

    Keep configuration, middleware definitions and routes fixed. Tests of boot,
    background workers or external stores should continue to build a fresh app.
    """
    from terp.core.idempotency import InMemoryIdempotencyStore
    from terp.core.runtime import restore_runtimes
    from terp.core.throttling import InMemoryThrottleStore

    app, runtime = _terp_app_session(terp_app_factory)
    # The framework owns these immutable composition objects. User state can
    # contain nested mutable values, so a shallow dict copy is insufficient.
    fixed = {"terp_module_specs", "terp_control_plane", "terp_transition_authority"}
    state = app.state
    initial = dict(state._state)
    local = {}
    memo = {}
    for key, value in initial.items():
        if key not in fixed:
            try:
                local[key] = deepcopy(value, memo)
            except Exception as exc:
                raise RuntimeError(
                    f"terp_app cannot copy app.state.{key}. Build a fresh app for this test."
                ) from exc
    # Routes refer to the original app. Keep that identity while isolating
    # mutable FastAPI maps (including local overrides), extra attributes and
    # lazy caches. Never turn frozen composition maps into writable dicts.
    attributes = vars(app).copy()
    restore_runtimes(runtime)
    try:
        state._state.update(local)
        for key, value in attributes.items():
            if type(value) is dict:
                setattr(app, key, value.copy())
        app.openapi_schema = None
        app.middleware_stack = None
        yield app
    finally:
        vars(app).clear()
        vars(app).update(attributes)
        state._state.clear()
        state._state.update(initial)
        for middleware in app.user_middleware:
            store = middleware.kwargs.get("store")
            if isinstance(store, (InMemoryIdempotencyStore, InMemoryThrottleStore)):
                store.reset()
