"""An opt-in equality filter for the name field of a generated module."""

import json
import keyword
import re
from pathlib import Path

from terp.cli import scaffold
from terp.cli.filter_view import catalog, render
from terp.cli.profiles import PROFILES
from terp.cli.proposal import _need, review, shapes, stock_schemas
from terp.cli.scaffold_frontend import frontend_files, list_gate, list_label
from terp.cli.scaffold_rules import RuleComments
from terp.core.decisions import DecisionLevel


def add_filter_parser(children):
    parser = children.add_parser(
        "exact-filter", help="Preview an exact name filter on a scaffolded list"
    )
    parser.add_argument("module")
    parser.add_argument("--field", choices=("name",), required=True)
    parser.add_argument(
        "--sort-name",
        choices=("asc", "desc", "default"),
        help="Order the generated list by name, or restore its original order. Omit to keep the current order.",
    )
    parser.add_argument(
        "--apply", metavar="PREVIEW_SHA256", help="Apply this exact preview"
    )


def _backend(name, model, profile, level, registered, comments):
    service = scaffold._service_py(model, name, "app", profile, level, comments)
    imports = profile.service_import_line
    if profile.service_base == "BaseService":
        imports += ", FilterField"
    else:
        imports += "\nfrom terp.core import FilterField"
    constructor = "FilterField"
    if model == "FilterField":
        imports += " as NameFilter"
        constructor = "NameFilter"
    _need(service.count(profile.service_import_line) == 1, "custom")
    service = service.replace(profile.service_import_line, imports)
    service += f'    filterable = ({constructor}("name", {model}.name),)\n'
    router = scaffold._router_py(model, name, "app", registered)
    # Refuse a changed scaffold rather than silently updating only half the API.
    signature = f"def list_{name}(session: SessionDep, pagination: PaginationDep)"
    call = "_service.list(session, skip=pagination.skip, limit=pagination.limit)"
    _need(
        router.count(signature)
        == router.count(call)
        == router.count("from fastapi import APIRouter")
        == 1,
        "custom",
    )
    router = router.replace(
        "from fastapi import APIRouter", "from fastapi import APIRouter, Query"
    )
    router = router.replace(
        signature,
        f"def list_{name}(\n"
        "    session: SessionDep,\n"
        "    pagination: PaginationDep,\n"
        "    name: str | None = Query(default=None, min_length=1, max_length=200),\n"
        ")",
    ).replace(
        call,
        '_service.list(\n        session, skip=pagination.skip, limit=pagination.limit, filters={"name": name}\n    )',
    )
    return service, router


def _ordered_service(service, model, direction):
    """Keep row visibility, filtering and pagination in the inherited service."""
    if direction == "default":
        return service
    _need(direction in ("asc", "desc"), "fields")
    field = "-name" if direction == "desc" else "name"
    # A generated model may itself be named SortField.
    anchor = "\n\nfrom app.modules."
    _need(service.count(anchor) == 1, "custom")
    return (
        service.replace(
            anchor, "\nfrom terp.core import SortField as _NameSort" + anchor
        )
        + f'    sortable = (_NameSort("name", {model}.name),)\n'
        + f'    default_sort = ("{field}",)\n'
    )


def propose(args):
    name = args.module
    _need(
        re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) and not keyword.iskeyword(name),
        "identifier",
    )
    _need(args.field == "name", "fields")
    requested = getattr(args, "sort_name", None)
    model, pascal = scaffold._model_name(name), scaffold._pascal(name)
    view = f"{pascal}List"
    backend = Path("app/modules") / name
    frontend = Path("frontend/src/modules") / name
    paths = [
        backend / "models.py",
        backend / "schemas.py",
        backend / "module.py",
        frontend / "module.tsx",
        frontend / "title.ts",
        backend / "service.py",
        backend / "router.py",
        frontend / f"{view}.tsx",
        frontend / f"{view}.test.tsx",
    ]
    i18n = Path("frontend/i18n.json")
    if i18n.exists() or i18n.is_symlink():
        paths.append(i18n)

    def edit(before):
        (
            table,
            schema,
            manifest,
            routes,
            title,
            service,
            router,
            screen,
            test,
            *locale,
        ) = before
        # A stock table, module and service must all agree on the permission profile, the decision
        # level and the release whose comments they have, and the table, module and router on
        # whether the app registers the module. A code-only module has the same table in both
        # releases, so its list says which one wrote it: today's names its module.
        shape = next(
            (
                (p, level, registered, comments)
                for p in PROFILES.values()
                for level in DecisionLevel
                for registered in shapes(name)
                for comments in RuleComments
                if table == scaffold._models_py(model, name, p, level, registered, comments)
                and manifest == scaffold._module_py(name, "app", p, level, registered, comments)
                and list_gate(name, p.write_action, comments) in screen
            ),
            None,
        )
        _need(shape is not None and schema in stock_schemas(model), "custom")
        profile, level, registered, comments = shape
        stock = frontend_files(
            name, pascal, model, profile.write_action, comments, existing_list=screen,
        )
        # A detached list can pass its component tests without changing the app.
        _need(routes == stock["module.tsx"], "custom")
        # A scaffold owner can change the label while keeping its catalog key.
        prefix = stock["title.ts"].split("message: ")[0] + "message: "
        _need(title.startswith(prefix) and title.endswith(" };\n"), "title")
        label = json.loads(title.removeprefix(prefix).removesuffix(" };\n"))
        _need(isinstance(label, str) and label.strip(), "title")
        original = (
            scaffold._service_py(model, name, "app", profile, level, comments),
            scaffold._router_py(model, name, "app", registered),
            stock[f"{view}.tsx"],
            stock[f"{view}.test.tsx"],
        )
        language, translated = catalog(name, locale[0] if locale else None)
        generated, route = _backend(name, model, profile, level, registered, comments)
        listing = render(
            name, view, model, language, list_gate(name, profile.write_action, comments),
            list_label(comments, screen),
        )
        order = "default"
        if (service, router, screen, test) != original:
            _need((router, screen, test) == (route, *listing), "custom")
            for order in ("default", "asc", "desc"):
                if service == _ordered_service(generated, model, order):
                    break
            else:
                raise ValueError("custom")
        chosen = requested if requested is not None else order
        return [
            table,
            schema,
            manifest,
            routes,
            title,
            _ordered_service(generated, model, chosen),
            route,
            *listing,
            *([translated] if locale else []),
        ]

    fields = dict(
        module=name, field="name", comparison="exact", min_length=1, max_length=200
    )
    if requested is not None:
        fields["sort_name"] = requested
    checks = [
        "terp verify --profile full --only api-client",
        "npm --prefix frontend run typecheck",
        "npm --prefix frontend test",
        "terp verify --profile full",
    ]
    return review(fields, paths, edit, checks, args.apply)
