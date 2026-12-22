class PriceEngine:
    def price(self, quantity: int) -> int:
        return quantity * 2


def get_engine() -> PriceEngine:
    return PriceEngine()
