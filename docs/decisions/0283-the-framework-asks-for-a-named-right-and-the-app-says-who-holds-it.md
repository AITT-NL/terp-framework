# 0283 — The framework asks for a named right, and the app says who holds it

- **Status:** Proposed on 2026-12-26. Accepted when it is merged. Held by
  `tests/architecture/test_platform_permissions.py` (who gets in, what may not be declared, the record
  of who reaches what), `tests/architecture/test_managing_includes_seeing.py` (that, and what `/me`
  says), `tests/architecture/test_handing_out.py` (nobody hands out more than they hold) and
  `packages/frontend/react-core/src/admin/rights.test.tsx` (what somebody sees who holds some of it).
- **Date:** 2026-12-26.
- **Relates:** builds on [ADR 0004](0004-typed-principal-role.md) and
  [ADR 0022](0022-role-model-agnostic-and-tenant-aware-login.md), which said that the roles belong to the
  app. Amends [ADR 0016](0016-permission-in-policy-enforced-as-grant.md) (a permission can also come with
  a role) and adds a fact to the record of
  [ADR 0139](0139-who-can-reach-what-is-pinned-not-merely-reportable.md).

## Context

An app declares its own roles. The kernel compared them by rank and never needed their names. The
packages beside it did: `Policy(read=Roles.ADMIN)` for users, groups, access, the audit trail, files,
webhooks, leases and synchronisation, and `Roles.VIEWER` for a person's own account. So an app with
`guest`, `staff` and `owner` had to give `owner` the rank 30, and a role below 10 could not open its own
profile. The browser had the same three numbers.

There was also no step between nothing and everything. An auditor who should read the trail had to become
an administrator, and so did a service desk that resets passwords. That is the workaround
[ADR 0089](0089-granting-is-an-operator-command.md) wanted to take away for an app's own permissions.

Taking the role out of those routes opens a hole that the role had closed. Somebody who may manage
accounts, and is no administrator, could make an administrator, or reset the password of one, and sign in
as them. Somebody who may manage grants could grant themselves the rest.

## Decision

1. **A framework package asks for a named right and never for a role:** `terp.users.read`,
   `terp.users.manage`, `terp.audit.read` and so on, each a constant of its package with a sentence that
   says what it allows. Names that start with `terp.` are the framework's. An app that declares one does
   not start, so a permission an app already has can never open a route of the framework.
2. **The app says who holds each right, in one place.** `PermissionModel(platform=(...))` takes
   `AUDIT_READ.assign(ADMIN, min_role=VIEWER)`: every administrator holds it, and anybody from a viewer up
   can get it as a grant. Without a lower `min_role` it comes with the role and nobody has to grant it.
   Managing something includes seeing it: `USERS_MANAGE.assign(STAFF)` is enough, and a grant of
   `terp.users.manage` also opens what asks for `terp.users.read`.
3. **What an app does not say goes to its administrator role,** the one it names with
   `PermissionModel(administrator=...)`, else the one called `admin`, else the highest. It is then a
   requirement of that role, exactly as before. So an app with the framework's three role names that
   changes nothing has the same record of who reaches what, and starts without recording it again.
4. **A permission of the app can come with a role too:** `Permission(..., held_from=ADMIN)`. Without it
   everybody needs the grant, administrators too, as [ADR 0016](0016-permission-in-policy-enforced-as-grant.md) has it.
   A policy that names the permission with another `held_from` than was declared stops the start.
5. **`SIGNED_IN` is for what everybody with an account may do:** their own profile, their second factor,
   closing their account. It is the lowest role the app declares. Which role a new account gets by
   signing up is the app's to say as well: `SelfService(role=GUEST)`. Without it that is rank 10, as it was.
6. **A right that was not worked out against the app's own roles lets nobody in.** A package cannot know
   those roles, so `create_app` works each one out. A guard that is built without that step refuses.
7. **Nobody hands out more than they hold.** Before a route gives, takes or replaces authority, it compares
   what the write is about with what the caller holds: a role by rank, a grant by name, a role in a module
   by rank there. An account or a group that holds more than the caller is not theirs to change, reset,
   fill or delete. The answer is a 403 `exceeds_own_authority`. It is asked once, just before the write and
   in the same transaction. Asking again at the commit would compare with what the write itself has just
   changed. The route writes the very row it compared, so when somebody else changed that account or role
   in between, the answer is a 409 and nothing is changed.
8. **The administrator role decides about every right up to its own rank,** also one it does not hold
   itself. Otherwise nobody could give the first grant of a permission that no role holds. It cannot give a
   right that only a higher role has, nor manage an account with a higher role.
9. **The commands of `terp` are not asked.** Whoever runs them has the database.
10. **It shows.** `terp inspect access` lists each right of the framework, who holds it, and whether the app
    said so. The recorded surface has `held_from`, and giving a right to a lower role counts as more people
    getting in. `/me` names the caller's rights and the app's own roles up to theirs, so the packaged
    administration shows somebody the sections they may use and nothing else. A grant that the caller's
    role is too low to use is not among them. The route adds this itself, so an app that answers `/me`
    from a user store of its own has it too.

## Consequences

- An app names its roles as its business does. The three names of the framework are a default.
- An app with a role below rank 10 has to record its access again: those people now reach their own account
  pages, and with them live updates. So has an app that calls its roles something else than `viewer`,
  `editor` and `admin`: the record now has the app's own names. For other apps the record stays as it is.
- A right that somebody was granted before the upgrade under a name that starts with `terp.` does nothing
  at first, and starts to work when the app lets that right be granted. The upgrade notes say to take
  such a grant away first.
- Two administrators who change different things about one person at the same moment both succeed: one gives
  a grant while the other resets the password, say. Each was allowed at that moment. Only a change to the
  same account or the same role is refused.
- An app with a role above `admin` closes a hole by upgrading: an administrator there could reset the
  password of that higher role.
- A capability router that is mounted by hand, without `create_app` or `build_guard`, refuses on the
  routes that hand out authority: it cannot say who is asking. With the framework's error handlers that is
  a 401.
- The commands, the check for the last administrator and live channels read the roles of the app that was
  composed last in the process, as the job runtime and the channels themselves already do. One process
  runs one app.
- Each such write by somebody below the highest role costs a few reads more. Other requests cost the same.
- A group is one for the whole app, and so is a grant. Where people work in one part of an app only, such as
  one tenant, that is the next decision.

## Alternatives considered

- **A setting per package for its role.** Eight settings, and still a role: the auditor would remain an
  administrator or everybody of a rank.
- **The administrator holds every permission of the app too.** That is what most people expect, and it
  would open routes in existing apps without anybody saying so. `held_from` lets an app choose it for each.
- **Only administrators may hand out authority.** Then managing accounts could be given to nobody else, which
  is the first thing people ask for.
- **Seeing and managing as two separate rights that an app gives side by side.** An app that forgets the
  first did not start, with a message about ranks. Nobody means managing without seeing.
- **A list of who may give what.** One more list to keep right. What somebody holds is already known.
