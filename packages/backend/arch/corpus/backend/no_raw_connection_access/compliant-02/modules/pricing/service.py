from app.modules.pricing import engine
from app.modules.pricing.engine import get_engine
from terp.core import BaseService


class PriceService(BaseService):
    model = Price

    def total(self, quantity: int) -> int:
        # The app's own function: only the framework's functions of these names are refused.
        return get_engine().price(quantity) + engine.get_engine().price(quantity)
