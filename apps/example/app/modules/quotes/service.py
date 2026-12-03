"""Quotes use the tenant-scoped service for every write."""

from terp.capabilities.tenancy import TenantScopedService

from app.modules.quotes.models import Quote
from app.modules.quotes.schemas import QuoteCreate, QuoteUpdate


class QuoteService(TenantScopedService[Quote, QuoteCreate, QuoteUpdate]):
    model = Quote
