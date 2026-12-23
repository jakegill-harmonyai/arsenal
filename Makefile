ANALYTICS_DIR ?= $(abspath ../products/analytics)
EXPLORER_DIR ?= $(abspath ../products/explorer)
export ANALYTICS_DIR EXPLORER_DIR

.PHONY: test test-shell test-ontology test-registrar test-compatibility test-integration test-products

test: test-compatibility test-shell test-ontology test-registrar

test-shell:
	$(MAKE) -C shell test

test-ontology test-registrar: test-%: %/web/node_modules/.package-lock.json
	cd $* && uv run --locked pytest -q
	npm --prefix $*/web run lint
	npm --prefix $*/web test
	npm --prefix $*/web run build
	npm --prefix $*/web run build:hosted

%/node_modules/.package-lock.json: %/package-lock.json %/package.json
	npm --prefix $* ci --no-audit --no-fund

test-compatibility:
	python3 -B -m unittest discover -s tests/compatibility -v

test-integration: tests/integration/node_modules/.package-lock.json
	bash tests/integration/run.sh

test-products: tests/integration/node_modules/.package-lock.json
	bash tests/integration/run.sh products
