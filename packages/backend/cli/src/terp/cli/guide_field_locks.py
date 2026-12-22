"""The `terp guide field-locks` topic."""

TOPIC = """\
Fields that can change only in some states

An approved quote keeps the amounts its approver saw. No screen, import or service should
change them afterwards. Declare that as a rule on the table, beside the Transitions rule
that moves its status (terp guide business-rules):

app/modules/quotes/models.py

```python
from decimal import Decimal
from typing import ClassVar

from sqlmodel import Field
from terp.core import BaseTable, LockedFields, RowAccess, Rules, Transitions


class Quote(BaseTable, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="quotes are the sales team's common work: everyone the policy admits reads "
        "and changes them")

    name: str = Field(max_length=200)
    note: str = Field(default="", max_length=200)
    status: str = Field(default="draft", max_length=16)
    revenue: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)

    rules: ClassVar[Rules] = Rules(
        Transitions("quotes.status-flow", "status", initial="draft",
                    moves={("draft", "approved"): None, ("approved", "draft"): None},
                    says="Approve a draft, or reopen an approved quote."),
        LockedFields("quotes.terms-locked", state="status", editable_in={"draft"},
                     fields=("name", "revenue"),
                     says="Change the name and the revenue of a quote while it is a draft."),
    )
```

Name both ids in the module's Decisions(...). A lock adds no column, so it needs no
migration, and it checks no stored row: a row that is locked today keeps its values.

What a lock does

- A field changes when the value saved differs from the value stored. 900 equals 900.00.
  In text a space or a capital is a change. So a form that sends every field back
  unchanged is accepted, and a field left out of a PATCH keeps its value.
- List the states in which the fields can change. Every other state is locked, also one
  you add to the moves later.
- A change to the fields and a move of the status never share a transaction, in either
  order. Without this, a caller could reopen a quote, change it and approve it in one
  request, and nobody would have seen it open.
- Creating a row sets the fields, also when the initial state is locked.
- Deleting or archiving the row, and every field the lock does not name, stay possible.
  An Invariant decides which rows can be archived.
- No permission lifts a lock. Who can reopen the row is the permission on that move.
- A statement that writes many rows at once is refused on the table: save each row through
  its service. Each saved row costs one more query, which reads the stored values.
- Raw SQL is not checked: a migration, a script or a database client can change a locked
  field. A service cannot, because the request session refuses raw SQL, lock or no lock.

What a lock can name: text, integer, decimal, date and boolean columns of its own table.
Not a reference, a timestamp, the status or a calculated column. To hold a calculated
column, lock every input of its formula. `terp verify --only rule-bounds` names a column
that can still change through an input nobody locks. Type a locked decimal as Decimal, or
Decimal | None, in each DTO that has it, so its digits arrive exactly.

What a refusal looks like

A 409 with the owner's sentence at the field, and nothing of the request is stored:

    {"code": "conflict",
     "detail": "The request conflicts with the current state of the resource.",
     "details": [{"code": "quotes.terms-locked", "loc": "revenue",
                  "msg": "Change the name and the revenue of a quote while it is a draft."}]}

Write the sentence for the person who reads it there. A form does not know the lock before
it saves, so show the fields as text in a locked state.

Change something after approval

Declare the move back, with the permission of whoever may reopen the row. Then reopen,
change and approve in three requests. In one service method, each service write commits on
its own, so three calls in a row are three transactions. Inside write_transaction, or on a
route with WriteSessionDep, they are one, and the lock refuses it. If the second step
fails, the row stays open: tell the user, and let them finish.

Test it through the routes:

tests/quotes/test_quotes_terms.py

```python
import uuid

from fastapi.testclient import TestClient
from terp.core import Principal, Roles, create_app

from app.modules.quotes import models
from app.modules.quotes.module import module


def test_an_approved_quote_keeps_its_terms(terp_module_db) -> None:
    terp_module_db(models.Quote)
    caller = Principal(id=uuid.uuid4(), role=Roles.EDITOR)
    client = TestClient(create_app([module], principal_provider=lambda: caller))
    created = client.post("/api/v1/quotes/", json={"name": "Shed", "revenue": "100.00"})
    url = f"/api/v1/quotes/{created.json()['id']}"

    def save(**changes):
        version = client.get(url).json()["version"]
        return client.patch(url, json={"version": version, **changes})

    assert save(status="approved").status_code == 200
    refused = save(revenue="120.00")
    assert refused.status_code == 409
    assert refused.json()["details"][0]["code"] == "quotes.terms-locked"
    assert save(revenue="100", note="Call first").status_code == 200  # the same revenue
    assert save(status="draft", revenue="120.00").status_code == 409  # a move and a change

    for step in ({"status": "draft"}, {"revenue": "120.00"}, {"status": "approved"}):
        assert save(**step).status_code == 200
    stored = client.get(url).json()
    assert (stored["status"], stored["revenue"]) == ("approved", "120.00")
```

Examples for the owner

`terp verify --profile quick` lists the examples a lock still needs in rules-examples.json:
an accepted change in a state that allows it, and a refused one in each other state. Give
the stored status and the old value of each field you change in before. Without them the
check cannot judge the example.

    {"id": "quotes.approved-revenue", "ruleId": "quotes.terms-locked", "operation": "update",
     "before": {"status": "approved", "revenue": "100.00"}, "changes": {"revenue": "120.00"},
     "grants": [], "expected": {"outcome": "refused", "reason": "conflict"}}

A field_locks row in the JSON names each case. lock_disagreements names an example, of any
rule on the table, whose expected outcome the lock contradicts.

Review a change

Run `terp inspect schema` to read a lock as its owner does: when the fields can change, and
for each locked state whether a move opens them, and its permission. A review
compares that for every field. "Looser while status is 'ordered'" means that somebody can
now change a field who could not before.

A changed Transitions rule gives every lock on that status a new revision, also when only
its sentence changed, because a new move can open a locked row. The owner accepts the lock
again, and the review says whether anything changed for the fields.

A tool that reads rules-surface.json refuses a record with a rule kind it does not know. If
Terp Studio manages the app, first ask whoever runs it whether it reads contracts 0.56.0.
Before that it shows none of the app's rules, and the owner cannot read what to approve.

What the tools leave to you

- An example is one save. Test a change and a move in one transaction yourself, as above.
- `terp verify --only rule-bounds` does not combine a lock with a row condition. If a move
  needs a field to be filled, someone must be able to fill it in a state before that move.
- `terp rules mutate` does not measure a lock, and `terp rules check-data` cannot check one,
  because no stored row shows how it changed. Both name the locks they left out.
"""
