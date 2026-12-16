"""Quote operations and the two grants that authorize status changes."""

from terp.core import Decisions, ModuleSpec, Policy

from app.modules.quotes.router import router
from app.modules.quotes.service import QuoteService
from control_plane.modules.quotes import QUOTES_APPROVE, QUOTES_PLACE

module = ModuleSpec(
    name="quotes",
    router=router,
    services=(QuoteService,),
    policy=Policy.default(),
    requires=("access",),
    permissions=(QUOTES_APPROVE, QUOTES_PLACE),
    decisions=Decisions(
        "quotes.discount-ceiling",
        "quotes.draft-archive",
        "quotes.margin",
        "quotes.status-flow",
    ),
)
