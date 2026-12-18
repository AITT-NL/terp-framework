TASKS = {
    "validate": (
        ["schemas.py"],
        "On create and PATCH, normalize the ticket name by stripping surrounding whitespace before the 200-character length check. Reject blank, null and non-string names with HTTP 422. Omitting the name on PATCH must still preserve it. Keep notes untouched and version required.",
    ),
    "preview": (
        ["schemas.py"],
        "Expose a read-only notes_preview on TicketRead. Collapse any runs of whitespace in notes to single spaces and trim the ends in the preview only. Up to 32 Unicode code points return the normalized text unchanged. Beyond that return the first 31 code points and a single U+2026 ellipsis, 32 total. Return empty string for whitespace-only. Preserve raw notes and reject attempts to write the preview. Document it in the response schema.",
    ),
    "filter": (
        ["service.py", "router.py"],
        "Add optional name query parameter to GET /api/v1/tickets/. Apply exact equality, including literal % and _, no case folding or trimming. Reject empty strings or over 200 characters with 422. Preserve the existing unfiltered behavior when absent, tenant scoping, skip, limit and the total before pagination. Use the inherited list method, no raw queries or in-memory filtering.",
    ),
}
GUIDE = {
    "validate": "Pydantic v2 validators in mode='before' run before Field constraints. Updates use model_dump(exclude_unset=True). Keep both generated input DTOs and their declared fields.",
    "preview": "Terp BaseSchema uses Pydantic v2 with str_strip_whitespace=True on input and output and ignores extra fields. BaseUpdateSchema forbids extras. Preserve raw notes including outer whitespace on all three DTOs while keeping name normalization. A computed_field can expose a read-only property. Reject attempts to set notes_preview on create too. Do not change unrelated input handling.",
    "filter": "Terp exports FilterField from terp.core. A service can declare filterable = (FilterField('code', Product.code),). Equality is the default. The inherited list(session, *, skip, limit, filters=None) accepts filters={'code': code} and ignores None values. FastAPI Query supports min_length and max_length.",
}
