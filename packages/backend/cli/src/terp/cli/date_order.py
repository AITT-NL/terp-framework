"""Preview one scaffolded date invariant without importing or executing an app."""

from __future__ import annotations

import ast
import keyword
import re
from pathlib import Path

from terp.cli import scaffold
from terp.cli.profiles import PROFILES
from terp.cli.proposal import _need, review, run_proposal, shapes
from terp.cli.scaffold_rules import RuleComments
from terp.core.decisions import DecisionLevel

# Where a registered manifest imports its ownership and its registry.
_REGISTRY = ("terp.core.module_names", "control_plane.modules")


def add_date_parser(children):
    parser = children.add_parser(
        "date-order", help="Preview a date rule on one scaffolded table"
    )
    parser.add_argument("module")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--same-day", choices=("allow", "reject"), required=True)
    parser.add_argument("--empty-end", choices=("allow", "reject"), required=True)
    parser.add_argument(
        "--apply",
        metavar="PREVIEW_SHA256",
        help="Apply this exact preview in the working copy",
    )


def _parse(source):
    tree = ast.parse(source)
    _need(
        all(
            isinstance(n, (ast.Import, ast.ImportFrom, ast.ClassDef, ast.Assign))
            or (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))
            for n in tree.body
        )
    )
    return tree


def _imports(tree):
    names = {}
    for node in tree.body:
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            for item in node.names:
                _need(not item.asname and item.name != "*" and item.name not in names)
                names[item.name] = (
                    "." * node.level + (node.module or "")
                    if isinstance(node, ast.ImportFrom)
                    else ""
                )
    return names


def _nullable(field, imports, reason):
    kind = ast.unparse(field.annotation)
    optional = kind.endswith(" | None")
    base = kind.removesuffix(" | None")
    _need(
        (base == "date" and imports.get("date") == "datetime")
        or (base == "datetime.date" and imports.get("datetime") == ""),
        reason,
    )
    return optional


def _date_field(fields, name, imports):
    _need(name in fields, "fields")
    field = fields[name]
    optional = _nullable(field, imports, "fields")
    if optional:
        _need(
            isinstance(field.value, ast.Constant) and field.value.value is None,
            "fields",
        )
    else:
        _need(field.value is None, "fields")
    return optional


def _model(source, inputs):
    tree = _parse(source)
    imports = _imports(tree)
    _need(
        imports.get("ClassVar") == "typing" and imports.get("BaseTable") == "terp.core"
    )
    _need(not any(isinstance(n, ast.Assign) for n in tree.body))
    tables = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    _need(len(tables) == 1, "table")
    table = tables[0]
    _need(
        table.name == scaffold._model_name(inputs["module"])
        and table is tree.body[-1]
        and not table.decorator_list
        and len(table.bases) == 1
        and ast.unparse(table.bases[0]) == "BaseTable"
        and [(kw.arg, ast.unparse(kw.value)) for kw in table.keywords]
        == [("table", "True")]
    )
    fields = {}
    for node in table.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, ast.Assign):
            _need(
                len(node.targets) == 1
                and ast.unparse(node.targets[0]) == "__tablename__"
            )
            continue
        _need(isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name))
        name = node.target.id
        _need(
            name not in fields and name not in ("Invariant", "Rules", "col", "ClassVar")
        )
        fields[name] = node
    start, end = inputs["start"], inputs["end"]
    _need(not _date_field(fields, start, imports), "fields")
    nullable = _date_field(fields, end, imports)
    _need(nullable or inputs["empty_end"] == "reject", "required")
    op = ">=" if inputs["same_day"] == "allow" else ">"
    condition = f'col("{end}") {op} col("{start}")'
    says = (
        f"{end} must be " + ("on or after " if op == ">=" else "after ") + start + "."
    )
    if inputs["empty_end"] == "allow":
        condition = f'col("{end}").is_null() | ({condition})'
        says += f" A missing {end} is allowed."
    elif nullable:
        condition = f'~col("{end}").is_null() & ({condition})'
        says += f" A missing {end} is refused."
    rule = (
        "rules: ClassVar[Rules] = Rules(\n"
        "        Invariant(\n"
        f'            "{inputs["rule_id"]}",\n'
        f"            {condition},\n"
        f'            says="{says}",\n'
        "        ),\n"
        "    )"
    )
    needed = ("Invariant", "Rules", "col")
    if "rules" in fields:
        _need(all(imports.get(n) == "terp.core" for n in needed))
        _need(
            ast.dump(fields["rules"]) == ast.dump(ast.parse(rule).body[0]), "conflict"
        )
        return source, nullable
    _need(not any(n in imports for n in needed))
    lines = source.splitlines(keepends=True)
    core = [
        n
        for n in tree.body
        if isinstance(n, ast.ImportFrom) and n.module == "terp.core"
    ]
    _need(len(core) == 1 and core[0].lineno == core[0].end_lineno)
    index = core[0].lineno - 1
    names = [item.name for item in core[0].names]
    _need(lines[index].strip() == "from terp.core import " + ", ".join(names))
    lines[index] = (
        "from terp.core import " + ", ".join(sorted([*names, *needed])) + "\n"
    )
    return "".join(lines).rstrip("\n") + "\n\n    " + rule + "\n", nullable


def _check_api(inputs, nullable, schemas, service, router):
    """Verify that these dates reach the scaffold's actual read and write paths.

    Return whether the router is the stock one of a module its app registers.
    """
    module = inputs["module"]
    model = scaffold._model_name(module)
    level = DecisionLevel.DECLARATION_FIRST
    stock = [
        ast.dump(ast.parse(scaffold._service_py(model, module, "app", PROFILES["shared"], level, comments)))
        for comments in RuleComments
    ]
    _need(ast.dump(ast.parse(service)) in stock, "binding")
    found = ast.dump(ast.parse(router))
    shape = [
        registered
        for registered in shapes(module)
        if found
        == ast.dump(ast.parse(scaffold._router_py(model, module, "app", registered)))
    ]
    _need(shape, "binding")
    tree = _parse(schemas)
    imports = _imports(tree)
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    _need(
        len(classes) == 3 and not any(isinstance(n, ast.Assign) for n in tree.body),
        "schema",
    )
    for suffix in ("Create", "Update", "Read"):
        base = "BaseUpdateSchema" if suffix == "Update" else "BaseSchema"
        matches = [cls for cls in classes if cls.name == model + suffix]
        _need(len(matches) == 1 and imports.get(base) == "terp.core", "schema")
        cls = matches[0]
        _need(
            not cls.decorator_list and [ast.unparse(b) for b in cls.bases] == [base],
            "schema",
        )
        fields = {}
        for node in cls.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                continue
            _need(
                isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name),
                "schema",
            )
            _need(node.target.id not in fields, "schema")
            fields[node.target.id] = node
        for name, optional in ((inputs["start"], False), (inputs["end"], nullable)):
            _need(
                name in fields
                and _nullable(fields[name], imports, "schema") == optional,
                "schema",
            )
            value = fields[name].value
            if suffix == "Read":
                _need(value is None, "schema")
            elif optional:
                _need(isinstance(value, ast.Constant) and value.value is None, "schema")
            elif suffix == "Create":
                _need(value is None, "schema")
            else:
                # A non-nullable PATCH date must remain omittable on unrelated edits.
                _need(
                    value is not None
                    and imports.get("Field") == "sqlmodel"
                    and ast.unparse(value)
                    == f"Field(default_factory={ast.unparse(fields[name].annotation)}.today)",
                    "schema",
                )
    return shape[0]


def _registry_import(node):
    return isinstance(node, ast.ImportFrom) and node.module in _REGISTRY


def _ownership(module, registered):
    """The stock manifest's registry imports and ownership argument, as syntax dumps."""
    level = DecisionLevel.DECLARATION_FIRST
    stock = scaffold._module_py(module, "app", PROFILES["shared"], level, registered)
    tree = ast.parse(stock)
    keywords = tree.body[-1].value.keywords
    return (
        [ast.dump(node) for node in tree.body if _registry_import(node)],
        [ast.dump(kw.value) for kw in keywords if kw.arg == "ownership"],
    )


def _manifest(source, inputs, already, registered):
    tree = _parse(source)
    # Exactly the registry binding the scaffold writes for the router's shape.
    registry, ownership = _ownership(inputs["module"], registered)
    _need(
        [ast.dump(node) for node in tree.body if _registry_import(node)] == registry,
        "binding",
    )
    tree.body = [node for node in tree.body if not _registry_import(node)]
    imports = _imports(tree)
    _need(imports.get("Decisions") == imports.get("ModuleSpec") == "terp.core")
    assignments = [
        node
        for node in tree.body
        if not isinstance(node, (ast.Import, ast.ImportFrom, ast.Expr))
    ]
    _need(len(assignments) == 1 and isinstance(assignments[0], ast.Assign))
    assignment = assignments[0]
    _need(
        len(assignment.targets) == 1 and ast.unparse(assignment.targets[0]) == "module"
    )
    call = assignment.value
    _need(
        isinstance(call, ast.Call)
        and ast.unparse(call.func) == "ModuleSpec"
        and not call.args
    )
    params = {kw.arg: kw.value for kw in call.keywords}
    _need(None not in params and len(params) == len(call.keywords))
    owner = [ast.dump(params.pop("ownership"))] if "ownership" in params else []
    _need(owner == ownership, "binding")
    _need("name" in params and ast.literal_eval(params["name"]) == inputs["module"])
    module = inputs["module"]
    service = scaffold._model_name(module) + "Service"
    _need(
        imports.get("router") == f"app.modules.{module}.router"
        and imports.get(service) == f"app.modules.{module}.service"
        and "router" in params
        and ast.unparse(params["router"]) == "router"
        and "services" in params
        and ast.unparse(params["services"]) == f"({service},)",
        "binding",
    )
    decision = params.get("decisions")
    _need(isinstance(decision, ast.Call) and ast.unparse(decision.func) == "Decisions")
    replacement = f'Decisions("{inputs["rule_id"]}")'
    if already:
        _need(
            ast.dump(decision) == ast.dump(ast.parse(replacement, mode="eval").body),
            "conflict",
        )
        return source
    _need(ast.get_source_segment(source, decision) == "Decisions()", "conflict")
    lines = source.splitlines(keepends=True)
    index = decision.lineno - 1
    row = lines[index].encode()
    lines[index] = (
        row[: decision.col_offset]
        + replacement.encode()
        + row[decision.end_col_offset :]
    ).decode()
    return "".join(lines)


def propose(args):
    module = args.module
    for name in (module, args.start, args.end):
        _need(
            re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) and not keyword.iskeyword(name),
            "identifier",
        )
    _need(args.start != args.end, "fields")
    fields = dict(
        module=module,
        start=args.start,
        end=args.end,
        same_day=args.same_day,
        empty_end=args.empty_end,
        rule_id=f"{module}.date-order",
    )
    directory = Path("app/modules") / module
    paths = [
        directory / name
        for name in ("models.py", "module.py", "schemas.py", "service.py", "router.py")
    ]

    def edit(before):
        model, nullable = _model(before[0], fields)
        registered = _check_api(fields, nullable, *before[2:])
        manifest = _manifest(before[1], fields, model == before[0], registered)
        return [model, manifest, *before[2:]]

    checks = [
        "terp inspect schema --format surface",
        "terp rules check-data --format json",
        f"terp rules mutate --rule {fields['rule_id']} --format json",
        "terp verify --profile full",
    ]
    return review(fields, paths, edit, checks, args.apply)


def run_date_order(args):
    return run_proposal(propose, args)
