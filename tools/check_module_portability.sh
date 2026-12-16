#!/usr/bin/env bash
# Exercise both sides of a trusted source transfer from this checkout.
# Requires a workspace npm ci, uv, Copier and Python 3.13 or newer.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
test -x node_modules/.bin/terp-routes || { echo "Run npm ci in the workspace first" >&2; exit 1; }
scratch=$(mktemp -d "${TMPDIR:-/tmp}/terp-portable-XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH
for app in source receiver; do
    copier copy --defaults --data frontend=true "$repo/template" "$scratch/$app"
    ln -s "$repo/node_modules" "$scratch/$app/frontend/node_modules"
done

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
terp module export inventory "$scratch/bundle" --apply

cd "$scratch/receiver"
terp module add "$scratch/bundle" --apply > "$scratch/applied.json"
terp unit manifest inventory > "$scratch/actual.json"
python - <<'PY'
import json
from pathlib import Path
def read(name):
    return json.loads((Path("..") / name).read_bytes())
preview, applied = read("preview.json"), read("applied.json")
assert preview["status"] == "preflight-only"
assert preview["files"] == applied["files"]
assert preview["review"] == applied["review"]
assert read("bundle/unit.json") == read("actual.json")
assert any("/migrations/versions/" in file for file in applied["files"])
assert any(file.startswith("frontend/src/modules/inventory/") for file in applied["files"])
assert read("receiver/frontend/i18n.json")["locales"]["en"]["messages"]["inventory.title"] == "Inventory"
PY
if terp module add "$scratch/bundle" --apply > "$scratch/duplicate" 2>&1; then
    echo "Duplicate installation succeeded" >&2
    exit 1
fi
grep -F 'already exists' "$scratch/duplicate"
export PYTHONPATH=.
terp migrate upgrade --database-url "sqlite:///$scratch/receiver.db"
terp openapi
terp inspect access --app app.main:build --format surface > authz-surface.json
python - <<'PY'
import json
import sqlite3
from pathlib import Path
assert "/api/v1/inventory/" in json.loads(Path("openapi.json").read_bytes())["paths"]
with sqlite3.connect("../receiver.db") as db:
    db.execute("SELECT id, name FROM inventory__inventory LIMIT 1")
PY
python -m pytest -q tests/inventory
cd frontend
for script in generate routes typecheck lint test build; do
    npm run "$script"
done
grep -F '"/inventory"' src/routes.gen.d.ts
echo 'Inventory passed the clean receiver trial'
