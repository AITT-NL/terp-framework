# 0284 — One person, a role in each tenant

- **Status:** Proposed on 2026-12-26. Accepted when it is merged. Held by
  `tests/architecture/test_a_role_in_each_tenant.py` (who gets in where, and what changes while a request
  is under way), `tests/architecture/test_people_of_a_tenant.py` (the routes that open tenants and say who
  belongs to them), `tests/architecture/test_tenants_declared.py` (what a module must say, and what the
  record and `/me` show) and `tests/architecture/test_cli_tenants.py` (the commands).
- **Date:** 2026-12-26.
- **Relates:** builds on [ADR 0283](0283-the-framework-asks-for-a-named-right-and-the-app-says-who-holds-it.md),
  whose last consequence it answers. Amends [ADR 0022](0022-role-model-agnostic-and-tenant-aware-login.md):
  signing the tenant into the token is no longer the way the framework recommends. The rows are still kept
  apart as [ADR 0017](0017-non-overridable-scope-predicate-and-registry.md) decided.

## Context

Terp kept the rows of tenants apart and stopped there. It had no list of tenants, nothing that said who
belongs to which one, and one role per account for the whole app. An app for several customers, branches or
schools had to build three things itself:

- **Somebody who works in two of them**, as an editor in one and a reader in the other. An account had one
  role, so it needed two accounts, or the higher role in both.
- **Somebody who runs one of them.** The only administrator there was ran the app. Making the head of one
  branch an administrator gave them every branch, every account and the audit log.
- **Which one a request is about.** The bundled way signed one tenant into the token at sign-in, so working
  in another meant signing in again, and somebody who was taken out of a tenant kept it until the token ended.

Each of these is a question about who may do what, so a mistake in an app's own answer is a leak between
customers.

## Decision

1. **An app switches tenants on where it is composed:** `create_app(tenancy=Memberships(identity))`, with
   `*TENANCY_OPERATIONS` in its catalog of operations. An app that does not is asked nothing below. It notices
   one thing: `/me` has a key `tenancy` more, which is `null`, and lists a role inside a module only where it
   counts.
2. **Two tables say it all:** a tenant with a name that is open or closed, and a membership: this account has
   this role in this tenant. The roles are the app's own, the same ones as everywhere.
3. **Every module says whose rows it has:** `tenancy=PER_TENANT`, or `tenancy=app_wide(reason=...)`. An app
   with tenants does not start while a module leaves it open. Neither does it when the answer and the tables
   disagree: a table of a tenant in a module for the whole app, or a table that all tenants share in a module
   that is per tenant, unless that table says why. The framework's own modules have said it.
4. **In a module that is per tenant, the role in the tenant counts** beside the role in the app and the role in
   that module, and the highest decides. Whoever does not belong to the tenant is refused, whatever their
   role in the app: running the app does not let somebody read a customer's rows. They can add themselves,
   and that is in the audit log. A route that is public stays so and asks for no tenant.
5. **In a module for the whole app, a role in a tenant gives nothing.** So the administrator of a tenant
   opens no accounts and reads no audit log.
6. **A request names its tenant in the `Terp-Tenant` header, and the guard looks the membership up each
   time.** Whoever belongs to one tenant need not name it. In a module that is per tenant, whoever belongs to
   several and names none is refused with `tenant_required`. It is not guessed, because a guess puts somebody's work with the wrong
   customer. A tenant that is closed, is not theirs, or does not exist gives one and the same answer,
   `not_a_member`.
7. **It is asked again when a write commits,** as the role and the grants already are. Whoever was taken out of
   the tenant while their request ran, or whose tenant was closed, has changed nothing. Neither has somebody whose role was
   lowered to one that the write does not take.
8. **The administrator of a tenant manages its people** through `/tenancy_members`: add an account by its
   e-mail address, change a role, take somebody out. Nobody gives a role above their own there or touches
   somebody who has one, as [ADR 0283](0283-the-framework-asks-for-a-named-right-and-the-app-says-who-holds-it.md) has it.
   Nobody changes or ends their own membership, so a tenant is not left to nobody by accident.
9. **Whoever runs the app manages the tenants** through `/tenancy`: open, rename, close, name an
   administrator, and leave one they helped. There is no delete. A closed tenant lets nobody in and keeps
   its rows.
10. **What somebody holds in a tenant counts when somebody else manages their account.** A service desk that
    may reset passwords cannot reset the one of a tenant's administrator, also when that tenant is closed.
11. **`RowAccess.owner(seen_by=ADMIN)` on a table of a tenant means the administrator of that tenant,** in the
    modules that are per tenant. On a table of the whole app it still means the role in the app, and so it
    does on any table that a module for the whole app reads. A role somebody was given inside one module never
    counted for `seen_by`, and still does not.
12. **It shows.** `terp inspect access` says for each module whether the tenants share it, with the reason. The
    recorded surface marks what is per tenant, and a change of that asks for a look in either direction: one
    way a role in a tenant starts to count, the other way its rows are for everybody. `/me` names the
    current tenant, what somebody is there, and whether there are more. Before there is one it promises nothing that
    only a module per tenant asks for. A request's log line names the tenant.
13. **`terp tenant` does the same from the command line,** for the first tenant, for a service account, and with
    `--id` for a tenant whose rows exist already. A name that could mean two of them is refused, not guessed.

## Consequences

- One account for one person, whatever the number of tenants. They switch without signing in again, and
  leaving a tenant counts from the next request on.
- Each request in an app with tenants costs one query more, also in a module for the whole app, so that a page
  there can show rows of the tenant somebody works in. In a module that is per tenant a write asks once more
  at the commit, and a permission that a route or a move asks for itself asks once more where the role in the app
  does not reach it. `/me` asks once more to know whether there are several.
- Whoever may add members learns whether an e-mail address has an account. It is that or a silent failure when
  they mistype one. They learn nothing else about it.
- A service account is added by command only. One that belongs to a single tenant names none in its requests,
  and adding it to a second would stop it. Only an operator should be able to do that.
- An installation with the tenancy package gets two empty tables, also when the app does not use them.
- `ModuleSpec.tenant_scoped` said that a module has rows of a tenant, and nothing read it. It stays for apps that
  pass it. `TenantMiddleware` and `tenant_from_bearer` stay too, for an app that finds the tenant itself.
- **Still one for the whole app:** groups, grants of a permission, and a role inside one module. A grant counts
  in every tenant somebody belongs to. A live channel asks for the role in the app. An audit row does not name
  the tenant. Inviting somebody who has no account is the app's own work. Each can be added when an app needs it.

- **The browser** keeps the choice for each tab, and a new tab starts where the last choice was. It names the
  tenant from the first answer on, also for who has only one, so being added to a second stops nothing. Going to
  another one loads the page again, so no screen shows a row of the one before. A tenant that is refused is asked
  about once: the page starts again in the one that is left, or asks where to work.
- The screens call a tenant an organisation. That is a text like every other, which an app replaces.
- `terp verify` opens the screens for tenants only in an app that has them (`frontend-screens`, ADR 0257). In
  another app nobody has the right to open them, and that is no fault of the app.

## Alternatives considered

- **The tenant in the token.** It saves the query. But then somebody signs in again to switch, and two tabs of
  one browser fight over one session. A page that retries a save after its token was renewed could save it with
  another customer. And who was taken out stays in until the token ends.
- **The tenant in the address,** `/t/north/invoices`. It is readable, and every route, client and link of every
  app would change. An app can still put it in the address of its pages and send the header from there.
- **A guess for whoever belongs to several,** such as the last one they used. The browser may do that, because
  somebody sees where they are. A script does not see it.
- **An administrator of the app is in every tenant.** Easier for support, and it makes one stolen account a leak of
  every customer. Adding oneself takes one request, and it is written down.
- **Roles of their own for each tenant.** Then nobody could say which roles there are, or check who reaches what
  before the app runs.
- **A module that says nothing counts as one for the whole app.** Forgetting it is then a leak that no test sees.
