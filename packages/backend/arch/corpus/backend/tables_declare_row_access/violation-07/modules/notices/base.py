from terp.core import BaseTable, OwnedMixin


class OwnedRecord(BaseTable, OwnedMixin):
    """An app-owned base: every record built on it has an owner."""
