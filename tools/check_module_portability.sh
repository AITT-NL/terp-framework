#!/usr/bin/env bash
# Requires workspace npm ci, uv, Copier and Python 3.13 or newer.
# This runs the trusted module's startup code, migrations, tests and frontend.
set -euo pipefail
case "$#:${1:-}" in
    0:) bundle="" ;;
    2:--trusted-export)
        bundle=$2
        [[ "$bundle" == /* ]] || bundle="$PWD/$bundle"
        for file in unit.json transfer.json; do
            test -f "$bundle/$file" || { echo "Missing $bundle/$file" >&2; exit 1; }
        done
        ;;
    *) echo "Usage: $0 [--trusted-export DIRECTORY]" >&2; exit 2 ;;
esac
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
test -x node_modules/.bin/terp-routes || { echo "Run npm ci in the workspace first" >&2; exit 1; }
temp_root=$(cd "${TMPDIR:-/tmp}" && pwd -P)
scratch=$(mktemp -d "$temp_root/terp-portable-XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH PYTHONOPTIMIZE
render_app() {
    copier copy --defaults --data frontend=true "$repo/template" "$1"
    ln -s "$repo/node_modules" "$1/frontend/node_modules"
}
render_app "$scratch/receiver"

# Use only the capabilities the clean app declares. The framework development
# environment contains extra entry points and could hide a missing dependency.
uv venv --python "${PYTHON_VERSION:-3.15}" "$scratch/env"
uv pip install --python "$scratch/env/bin/python" \
    -e packages/spec -e packages/backend/core \
    -e packages/backend/arch -e packages/backend/cli -e packages/backend/migrations \
    -e packages/backend/capabilities/auth -e packages/backend/capabilities/identity \
    -e packages/backend/capabilities/users -e packages/backend/capabilities/groups \
    -e packages/backend/capabilities/access -e packages/backend/capabilities/audit \
    uvicorn pytest httpx httpx2 'psycopg[binary]'
export PATH="$scratch/env/bin:$PATH"

if [[ -z "$bundle" ]]; then
    render_app "$scratch/source"
    cd "$scratch/source"
    terp new module inventory
    python - <<'PY'
import json
from pathlib import Path
p = Path("frontend/src/modules/inventory/title.ts")
p.write_text(p.read_text().replace('message: "Inventory"', 'message: "Voorraad"'))
p = Path("frontend/i18n.json")
catalog = json.loads(p.read_bytes())
catalog["locales"]["en"]["messages"]["inventory.title"] = "Inventory"
p.write_text(json.dumps(catalog, indent=2) + "\n")
PY
    PYTHONPATH=. terp migrate make inventory --database-url "sqlite:///$scratch/source.db"
    terp module verify inventory --portable "$scratch/receiver" > "$scratch/preview.json"
    test ! -e "$scratch/receiver/app/modules/inventory"
    bundle="$scratch/bundle"
    terp module export inventory "$bundle" --apply
else
    cd "$scratch/receiver"
    terp module add "$bundle" > "$scratch/preview.json"
fi

cd "$scratch/receiver"
terp module add "$bundle" --apply > "$scratch/applied.json"
module=$(python - "$bundle" <<'PY'
import sys
from pathlib import Path
from terp.cli.units import read_document, same_document, validate

bundle = Path(sys.argv[1])
unit = validate(read_document(bundle / "unit.json"))
preview = read_document(Path("../preview.json"))
applied = read_document(Path("../applied.json"))
assert preview.get("status") == "preflight-only" or preview.get("apply") is False
assert preview["files"] == applied["files"]
assert same_document(preview["review"], applied["review"])
for path in read_document(bundle / "transfer.json")["files"]:
    assert Path(path).read_bytes() == (bundle / path).read_bytes(), path
if bundle == Path.cwd().parent / "bundle":
    assert any("/migrations/versions/" in file for file in applied["files"])
    assert any(file.startswith("frontend/src/modules/inventory/") for file in applied["files"])
    assert read_document(Path("frontend/i18n.json"))["locales"]["en"]["messages"]["inventory.title"] == "Inventory"
print(unit["name"])
PY
)
terp unit manifest "$module" > "$scratch/actual.json"
python - "$bundle" <<'PY'
import sys
from pathlib import Path
from terp.cli.units import read_document, same_document
assert same_document(read_document(Path(sys.argv[1]) / "unit.json"), read_document(Path("../actual.json")))
PY
if terp module add "$bundle" --apply > "$scratch/duplicate" 2>&1; then
    echo "Duplicate installation succeeded" >&2
    exit 1
fi
grep -F 'already exists' "$scratch/duplicate"
export PYTHONPATH=.
terp migrate upgrade --database-url "sqlite:///$scratch/receiver.db"
terp openapi
terp inspect access --app app.main:build --format surface > authz-surface.json
if [[ "$bundle" == "$scratch/bundle" ]]; then
    python - <<'PY'
import json
import sqlite3
from pathlib import Path
assert "/api/v1/inventory/" in json.loads(Path("openapi.json").read_bytes())["paths"]
with sqlite3.connect("../receiver.db") as db:
    db.execute("SELECT id, name FROM inventory__inventory LIMIT 1")
PY
fi
# Both roots are allowed by the transfer inventory. An explicit tests
# argument alone silently drops tests under the application package.
test_roots=(tests)
if [[ -d app/tests ]]; then test_roots+=(app/tests); fi
python -m pytest -q "${test_roots[@]}"
cd frontend
for script in generate routes typecheck lint test build; do
    npm run "$script"
done
if [[ "$bundle" == "$scratch/bundle" ]]; then
    grep -F '"/inventory"' src/routes.gen.d.ts
fi
echo "$module passed the clean receiver trial"
