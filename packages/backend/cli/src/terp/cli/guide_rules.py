"""The exact remediation ``terp guide <rule>`` prints for the rules that need more than their
checker's docstring: a decision path, in the order an author meets it."""

DETAILS: dict[str, str] = {
     "escape_hatch_budget": """\
Compliant decision path for an escape-hatch budget finding

The budget maps each opt-out marker to the number of times the code carries it, and
the two must match exactly: escape-hatch-budget.json for `# arch-allow-*` markers,
frontend/escape-hatch-budget.json for `// terp-allow-*` markers. Each finding says
which way they differ.

1. "'<marker>' (xN) is not in the budget" (the frontend says "unbudgeted marker
    '<marker>' used N time(s)"), or "rose to N (budget M)": the code carries a marker
    the budget has no line for, or more of it than the line allows.
    - When the marker hides a violation that has a sanctioned fix, fix the violation
      and remove the marker. That is the default; `terp guide <rule>` names the fix.
    - When a recipe prescribes the marker for that one site (the single
      decrypt_config call in the composition root, `terp guide secrets`), keep it with
      its reason after the colon. Its line in the budget, with the count the finding
      names, is a proposal: a person approves it, never its author. Name the marker
      and its reason in your report.
2. Who approves the line, and where. This check only compares counts, so it passes
    once the line matches, whoever wrote it; the approval is a person's:
    - In Terp Studio, the project's owner, under Controles. Studio raises the request
      from this finding by itself, showing the marker, its count, where it stands and
      the reason in its comment, and writes the line once the owner approves: nobody
      needs to edit the budget first. A line someone added is put to the owner as
      well, and Studio's own check stays red until the owner has approved that count.
    - Elsewhere, the reviewer of the change approves the line in the diff.
3. "dropped to N (budget M)": a marker went away. Lower the budget to lock in the
    win; that needs no approval.
4. "names no rule with a governed opt-out", or "is the rule name": a typo, a stale
    name, or the rule's name where its marker token belongs. Use the token the finding
    suggests, or remove the entry.
5. "review date passed (review-by:YYYY-MM-DD)", in the frontend "has a passed review
    date (review-by:YYYY-MM-DD)": re-justify the exception with a new date, or remove
    the marker.

This rule has no marker of its own: governance cannot be waived by the mechanism it
governs.
""",
     "no_adhoc_config_decrypt": """\
Compliant decision path for decrypting a sealed configuration value

1. Decrypt in exactly one place: a function registered with
    @register_decrypt_call_site in the composition root, which `terp guide secrets`
    shows. Everywhere else, pass the sealed value to that function; never decrypt it.
2. That one site carries `# arch-allow-no-adhoc-config-decrypt: <reason>` on or
    immediately above the call. It is the only marker this rule takes.
3. The marker's line in escape-hatch-budget.json is a person's to approve, never the
    author's: `terp guide escape_hatch_budget`.
""",
     "not_null_columns_are_backfilled": """\
Compliant decision path for a new NOT NULL column

1. Decide what the rows that already exist should hold. That is the whole question;
    the statement fails precisely because it never answers it.
2. When a literal answers it, give the column a server_default. The database writes it
    into every existing row as it adds the column, and new rows still take the
    model-side default:
        op.add_column('note', sa.Column('rank', sa.Integer(), nullable=False,
                                        server_default='0'))
3. When no literal is right - the value has to be computed, or looked up - use
    expand/contract across two releases: add the column NULLABLE, back-fill it (a
    backfill job: an expand-only revision writes no existing row), and tighten it to NOT
    NULL in a LATER release, once nothing writes a NULL. That tightening is a contract step
    `no_destructive_migrations` reports, and it takes that rule's marker after review.
4. Do not make the column nullable in the model merely to silence this. The model is
    the contract; if the field is genuinely optional, say so there and the finding goes
    away on its own.
5. Opt out only for a table that genuinely holds no rows in any environment - a table
    this release introduces, or one seeded from empty - with
    `# arch-allow-not-null-columns-are-backfilled: <reason>` naming which. A table
    created in the same upgrade() needs no marker; it is already exempt.
""",
     "no_destructive_migrations": """\
Compliant decision path for a step that is safe only against an empty database

1. Do not delete the revision's intent, and do not move the statement somewhere the
    rule cannot read it (a variable, a helper in another module, a name computed at run
    time). A helper in the same revision is read as part of upgrade(). The finding is about
    rows production holds and the release still running while you migrate; neither is
    in your scratch database, which is why every local test passed.
2. Split the change across releases - expand, backfill, contract:
    - rename: add the new column or table beside the old one, write both, backfill the
      new one, move the readers; drop the old name in a LATER release.
    - type change: add a column of the new type, backfill it, move the readers; drop
      the old column in a LATER release.
    - NOT NULL: backfill every NULL and make every writer set a value now; tighten it in
      a LATER release, once nothing writes a NULL.
    - constraint: clean or backfill the rows now; add the constraint in a LATER release.
    - drop: stop reading and writing it in one release; drop it in a LATER one.
    Every backfill is a job, not a statement in the revision: a data write holds a lock
    while the previous release still serves, and the expand release already copes with
    the rows it has not filled.
3. The contract step is genuinely destructive, so it is the one that carries
    `# arch-allow-no-destructive-migrations: <reason>`, on or immediately above the
    operation, after a human review, naming the release that expanded it. Each marker
    spends the app's escape-hatch budget.
4. A step on a table this same upgrade() creates is already exempt, and so is a unique,
    foreign-key or unique-index constraint on columns this upgrade() adds nullable with
    no server_default. A type WIDENING is reported because the revision cannot say it
    is one: justify it with the marker rather than splitting it.
""",
     "no_raw_outbound_http": """\
Compliant decision path for outbound HTTP

1. Preserve the requested integration and its external contract. Removing the live
    call, returning static/local data, or moving the client import to an unscanned
    helper only to make the gate green is not a compliant fix.
2. Use the maintained capability whose semantics match:
    - an HTTP call to a host you can name: terp-cap-egress (EgressClient, with that
      exact host on its EgressPolicy allowlist);
    - signed webhook POST delivery to subscriber URLs: terp-cap-webhooks;
    - sending e-mail: terp-cap-mail (configure_mail once in the composition root,
      send_mail per message) - never smtplib. `terp guide mail`.
3. There is no sanctioned path to an ARBITRARY host: EgressPolicy takes exact hostnames
    and refuses wildcards, so a feature that must fetch whatever URL a user supplies has
    no compliant implementation today.
4. When no matching capability exists, stop and report the missing capability. Leave
    the check red until a human approves an escape hatch or the platform supplies a
    reviewed adapter capability. Do not create an app-local helper package merely to
    move the raw client outside the scanner.
5. A new adapter capability must expose a narrow domain API and centrally enforce a
    fixed destination allowlist, HTTPS, SSRF-safe DNS/IP handling, redirect policy,
    bounded timeouts and response sizes, credentials from settings, and egress audit.
    App modules import only that declared capability's public domain seam.
""",
}
