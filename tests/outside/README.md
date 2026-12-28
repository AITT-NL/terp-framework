# The example app, seen from outside

These tests start `apps/example` as a program of its own, on PostgreSQL, and meet it over HTTP as a
client does. They hold two things ([ADR 0273](../../docs/decisions/0273-the-example-apps-answers-are-recorded-from-outside.md)):

- `test_recorded_answers.py` plays the cases in `cases/`: requests with the whole answer beside
  each, and the rows that changed. They say **what is**. What must hold is said by
  `tests/runtime_security/`, by the tests of each part and by the second file here.
- `test_same_moment.py` lets requests meet, on two instances of the app and one database, and
  asserts a rule about the rows.

`TERP_TEST_POSTGRES_URL` names the server, as it does for every test on PostgreSQL. Its user must be
a superuser: the rows are put back after each case without checking references meanwhile. The app does not
get the other settings of your machine, nor those of a `.env` beside the example app.

```bash
uv run pytest tests/outside
```

## When the test is red

It names each kind of difference once, over all cases:

```text
1. answers[].body.detail "The requested resource was not found." became "Not here."
   in 25 case(s): access: removing a grant that is not there; groups: one that is not there; ...
   if your change means this: uv run python tests/outside --accept 'answers[].body.detail ...'
```

A kind is the place and all that is taken there: `answers[].headers.link is new: "</a>"`, or
`rows.audit_event[] is new: {...}` with the whole row. So two headers or two rows are two kinds. A header
`is new` where the answer had none of its own; it may be another value of one in `every-answer.json`.

- **You did not mean it:** the change has a fault. Look at the first case.
- **You meant it:** run the command under it. It writes that one kind into the files and nothing
  else. Run the test again for the next kind, and read the diff before you commit it: it is what a
  client of an app will notice after the upgrade. Say it in a release note (`changelog.d/`).

There is no option that takes every difference. With one, a change with a fault in it would be
recorded as right by the same command as the change that was meant, and nobody would have read it.

A line such as `a later step needs {1.id}, which answer 1 does not have` has no command. The case stopped
there, so its later answers and its rows were not compared. When your change means it, take the other
differences of the case, write the step again by hand, and run the test once more.

## A case

```json
{
  "name": "a member goes and loses the right",
  "steps": [
    {"as": "admin", "call": "DELETE /api/v1/groups/<group 1>/members/<member>", "answer": {"status": 204}},
    {"as": "member", "call": "DELETE /api/v1/notes/<note 1>", "answer": {"status": 403, "body": {}}}
  ],
  "rows": {"user_group_member": [{"gone": "<membership 1>"}]}
}
```

- `as` is the person who asks; without it nobody is signed in. `body` and `headers` are sent.
- `answer` is the whole answer. A header stands there only where it is not the one of
  `every-answer.json`, which holds what every answer carries. `date`, `server`, `content-length` and
  how much of a rate limit is left are not shown.
- `rows` has every row that is `new` (with the columns that are filled), `changed` (each column with
  what it was and what it is) or `gone`, audit rows included. After the case the rows are put back.
- `outside_seed.py` writes the starting rows and `outside_app.py` lists the people.

What differs per run has a name:

| In a case | What it is |
|---|---|
| `<editor>`, `<journal 1>`, `<tenant acme>` | the id of a starting row |
| `<id 1>`, `<secret 1>` | an id or a random text made in this case; the same one has the same name everywhere in it |
| `<signed token>` | an access token |
| `<now>`, `<now+60min>`, `<today-1d>` | a moment or a day, from the beginning of the case |
| `<request 2>` | the id of the request of the second step |

A value that was there before the case is never replaced. So a secret of the starting rows that
comes back in an answer is seen. In a request `{1.id}` is the field `id` of the first answer,
`{1.cookie.terp_refresh}` a cookie it set, and `{key}` a text of this case alone.

## A new case

Write the name and the steps without `answer`, and run `uv run python tests/outside --record`. It
fills only cases that have no answer. Then read what it wrote. A wrong answer is a fault to repair,
not a case.

Write a case because there is a new behaviour, not to have more of them: each is read again at every
meant change. What always needs cases of its own is who may see and change which row, because no other
case notices a mistake there. Every operation that all apps share has a case with its good answer, and
a test holds that.

An answer that depends on how fast the machine is, such as one after a wait of two seconds, has no
place here.

## Requests that meet

`meet` holds the table that the requests write. Reads go on, so each request reads what it judges
and then waits. When all wait, it lets go. So they meet on every machine, and `meet` is red when they did
not. The assertion is a rule, such as "one administrator is left", because which request wins differs per
run.
