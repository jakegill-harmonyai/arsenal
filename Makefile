ANALYTICS_DIR ?= $(abspath ../products/analytics)
EXPLORER_DIR ?= $(abspath ../products/explorer)
export ANALYTICS_DIR EXPLORER_DIR

.PHONY: test test-shell test-ontology test-registrar test-compatibility test-integration test-products

test: test-compatibility test-shell test-ontology test-pipelines test-registrar test-mcp

.PHONY: test-mcp test-pipelines
test-mcp:
	cd modules/mcp/apps/api && uv run --locked pytest -q

test-pipelines:
	cd modules/ontology/apps/sdk/pipelines && uv run --locked pytest -q

test-shell:
	$(MAKE) -C modules/shell test

test-ontology test-registrar: test-%: modules/%/apps/web/node_modules/.package-lock.json
	cd modules/$*/apps/api && uv run --locked pytest -q
	npm --prefix modules/$*/apps/web run lint
	npm --prefix modules/$*/apps/web test
	npm --prefix modules/$*/apps/web run build
	npm --prefix modules/$*/apps/web run build:hosted

%/node_modules/.package-lock.json: %/package-lock.json %/package.json
	npm --prefix $* ci --no-audit --no-fund

test-compatibility:
	python3 tools/clients/generate.py --check
	python3 -B -m unittest discover -s tests/compatibility -v

test-integration: tests/integration/node_modules/.package-lock.json
	bash tests/integration/run.sh

test-products: tests/integration/node_modules/.package-lock.json
	bash tests/integration/run.sh products

.PHONY: generate-clients test-clients test-developer

generate-clients:
	python3 tools/clients/generate.py

test-clients:
	bash tools/clients/test.sh

test-developer: tests/integration/node_modules/.package-lock.json
	bash tools/clients/test.sh developer
