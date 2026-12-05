"""The fixture app, and one whose orders module leaves a rule out of its set."""

from dataclasses import replace

from terp.core import ControlPlane, Decisions, ModuleSpec, Policy, create_app
from terp.core.operations import OperationCatalog

from decision_fixture_app.modules.orders.module import ESTIMATE, FREIGHT
from decision_fixture_app.modules.orders.module import module as orders
from decision_fixture_app.modules.pricing.module import module as pricing

PLANE = ControlPlane(operations=OperationCatalog(operations=(ESTIMATE,)))
#: Mounted, and not one of the app's own modules: the view leaves it out.
STATUS = ModuleSpec(name="status", policy=Policy.default())


def build():
    return create_app([orders, pricing, STATUS], control_plane=PLANE)


def build_refused():
    return create_app([replace(orders, decisions=Decisions("orders.margin", FREIGHT)), pricing, STATUS], control_plane=PLANE)
