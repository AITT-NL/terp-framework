"""``tickets`` manifest — the entire public surface; profile ``tenant-private``."""

from __future__ import annotations

from terp.core import Decisions, ModuleSpec, Policy

from app.modules.tickets.router import router
from app.modules.tickets.service import TicketService

module = ModuleSpec(
    name="tickets",
    router=router,
    policy=Policy.default(),
    services=(TicketService,),
    # Declaration-first (`terp guide business-rules`). For example, on a table with
    # a decimal discount_pct, import Invariant, Rules and col from terp.core in models.py.
    # rules: ClassVar[Rules] = Rules(
    #     Invariant("quotes.discount", col("discount_pct") <= 25, says="Discounts cannot exceed 25%."),
    # )
    # List each rule ID here as in Decisions("quotes.discount"). Use Custom(...) for code decisions.
    decisions=Decisions(),
)
