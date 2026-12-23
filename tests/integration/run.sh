#!/usr/bin/env bash
# Only test the containers started by this invocation, even in a configured developer shell.
set -euo pipefail
unset WORKSPACE_URL COMPOSE_PROFILES
export WORKSPACE_BUILD=workspace-test
if [[ ${TEST_PORT:-0} == 5391 ]]; then
  echo "Port 5391 is reserved for the installed workspace" >&2
  exit 2
fi
if [[ ${1:-} == products || ${1:-} == developer ]]; then
  for directory in "${ANALYTICS_DIR:?Set ANALYTICS_DIR}" "${EXPLORER_DIR:?Set EXPLORER_DIR}"; do
    if [[ ! -f "$directory/apps/web/Dockerfile.hosted" || ! -f "$directory/apps/api/Dockerfile" ]]; then
      echo "Expected a product checkout under $directory" >&2
      exit 2
    fi
  done
  ANALYTICS_DIR=$(cd "$ANALYTICS_DIR" && pwd)
  EXPLORER_DIR=$(cd "$EXPLORER_DIR" && pwd)
  export ANALYTICS_DIR EXPLORER_DIR
fi

cd "$(dirname "$0")"
project="platform-test-$$-$RANDOM"
files=(-f compose.yaml)
compose() { docker compose --env-file /dev/null -p "$project" "${files[@]}" "$@"; }
workspace() {
  SHELL_BASE_WORKSPACE=$(node workspace.mjs base)
  SHELL_WORKSPACE=$(node workspace.mjs "$1")
  export SHELL_BASE_WORKSPACE SHELL_WORKSPACE
  # Preserve the seeded API containers and the addresses their web proxies resolved.
  if [[ "$1" == products ]]; then
    compose build analytics-api analytics-web explorer-api explorer-web
  else
    compose build
  fi
  if ! compose up --no-build --detach --wait; then
    compose logs --tail 60 shell
    return 1
  fi
  local address
  address=$(compose port shell 8080)
  [[ "$address" == 127.0.0.1:* ]]
  export WORKSPACE_PORT="${address##*:}"
  curl --retry 12 --retry-delay 1 --retry-connrefused --max-time 5 -fsS "http://$address/readyz" >/dev/null
  node ../../modules/shell/apps/web/verify-workspace.mjs
}
scratch=""
cleanup() {
  compose down --volumes --remove-orphans --rmi local
  if [[ -n "$scratch" ]]; then
    rm -f "$scratch/registry.yaml"
    rmdir "$scratch"
  fi
}
trap cleanup EXIT
if [[ ${1:-} == developer ]]; then
  : "${DEVELOPER_PYTHON:?Run make test-developer to install the clients first}"
  scratch=$(mktemp -d)
  export DEVELOPER_REGISTRY="$scratch/registry.yaml"
  cat ../../modules/ontology/apps/api/examples/registry.yaml > "$DEVELOPER_REGISTRY"
  cat >> "$DEVELOPER_REGISTRY" <<'YAML'

sql_profiles:
  exception_export: {connector: postgresql, url_env: EXCEPTION_READER_URL, schema_name: published}
YAML
  files+=(-f developer.yaml)
fi
workspace core
compose exec -T ontology-api python -m examples.erp.seed --home /data --url http://127.0.0.1:8000
registrations=$(node setup-contracts.mjs)
# setup-contracts emits only the two fixture setting names and their validated UUIDs.
export $registrations
TEST_PORT="$WORKSPACE_PORT" node verify-registrar.mjs

if [[ ${1:-} == products || ${1:-} == developer ]]; then
  files+=(-f products.yaml)
  workspace products
  node verify-catalogs.mjs
  TEST_PORT="$WORKSPACE_PORT" node verify-products.mjs
  node verify-contracts.mjs
  if [[ ${1:-} == developer ]]; then
    "$DEVELOPER_PYTHON" verify-developer.py
  fi
  compose stop registrar-api
  node verify-contracts.mjs --offline
fi
