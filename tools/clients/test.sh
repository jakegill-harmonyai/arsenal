#!/usr/bin/env bash
# Test only wheels installed outside the source tree.
set -euo pipefail
cd "$(dirname "$0")/../.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
unset PYTHONPATH
python3 tools/clients/generate.py --check
for package in modules/ontology/apps/sdk/{application,management}; do
  uv build --wheel --out-dir "$tmp/wheels" "$package"
done
for name in sdk management; do
  uv venv --python '>=3.11' "$tmp/$name"
  uv pip install --python "$tmp/$name/bin/python" "$tmp/wheels/industrialize_ontology_$name"-*.whl
  "$tmp/$name/bin/python" -I -c "import industrialize.ontology.$name"
done
# The pipeline SDK needs Python 3.13 and the data model from the API package.
for package in modules/ontology/apps/{api,sdk/pipelines}; do
  uv build --wheel --out-dir "$tmp/pipelines" "$package"
done
uv venv --python 3.13 "$tmp/authoring"
uv pip install --python "$tmp/authoring/bin/python" "$tmp/pipelines/"*.whl
"$tmp/authoring/bin/python" -I -c "import industrialize.ontology.pipelines"
uv venv --python '>=3.11' "$tmp/all"
export DEVELOPER_PYTHON="$tmp/all/bin/python"
uv pip install --python "$DEVELOPER_PYTHON" "$tmp/wheels/"*.whl pytest pyarrow "mcp>=1.30,<2"
"$DEVELOPER_PYTHON" -I -m pytest -q tests/developer
(cd modules/mcp/apps/api && uv run --locked pytest -q)
if [[ ${1:-} == developer ]]; then
  bash tests/integration/run.sh developer
fi
