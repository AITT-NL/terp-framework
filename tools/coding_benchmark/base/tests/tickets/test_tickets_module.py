"""Tests for the ``tickets`` module.

These start at the manifest, because that is what decides who may reach this module at
all — and they are here so the module is not born untested (``modules_ship_tests``).
When adding a custom write, exercise its route with a caller who may perform it and a
caller or input it must refuse. Read the stored result in a fresh request after refusal.
``test_tickets_access.py`` beside this file sends requests as different callers; start a
route test from its setup. ``terp guide testing`` starts with that recipe, adds the setup
for a module with a permission, and shows a stale-edit example.
"""

from __future__ import annotations

from app.modules.tickets.module import module
from app.modules.tickets.service import TicketService


def test_the_manifest_declares_the_module_and_its_data_layer() -> None:
    assert module.name == "tickets"
    # Declaring `services` is what makes the data layer visible to `terp inspect access`
    # and to Studio; an undeclared one is a warning there and a blank in the diagram.
    assert TicketService in module.services


def test_writing_requires_more_authority_than_reading() -> None:
    # The profile's whole point, and the one line of the manifest that is worth
    # asserting rather than reading: if a later edit ever levels these two, everyone who
    # can see a record can also change one, and nothing else in the gate would say so.
    policy = module.policy
    assert policy.authenticated
    assert policy.write_requirement.min_rank > policy.read_requirement.min_rank
