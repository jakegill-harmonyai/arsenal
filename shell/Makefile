SHELL_ADDR ?= 127.0.0.1:5390

.PHONY: build demo run test image

web/node_modules/.package-lock.json: web/package.json web/package-lock.json
	npm --prefix web ci --no-audit --no-fund

build: web/node_modules/.package-lock.json
	npm --prefix web run build
	uv sync --locked

demo: build
	npm --prefix web run examples
	test -f .local/application.json || cp examples/application.json .local/application.json

run: demo
	SHELL_ADDR="$(SHELL_ADDR)" SHELL_CONFIG=.local/application.json SHELL_PRODUCTS=.local/products SHELL_STATE=.local/state.json .venv/bin/python -m src.main

test: demo
	.venv/bin/ruff check src tests
	.venv/bin/pytest -q
	npm --prefix web run verify

image:
	docker build -f cmd/shell/Dockerfile -t platform-shell:local .

# Workspace access is independent of the products installed on the spoke.
SPOKE_KUBECONFIG ?= $(HOME)/.config/k3d/kubeconfig-spoke.yaml
SPOKE_CONTEXT ?= k3d-spoke
WORKSPACE_PORT ?= 5391
WORKSPACE_SERVICE ?= workspace

.PHONY: workspace workspace-spoke example-dashboards verify-workspace
workspace workspace-spoke:
	kubectl --kubeconfig "$(SPOKE_KUBECONFIG)" --context "$(SPOKE_CONTEXT)" -n workloads port-forward --address 127.0.0.1 service/$(WORKSPACE_SERVICE) $(WORKSPACE_PORT):8080

example-dashboards:
	WORKSPACE_PORT="$(WORKSPACE_PORT)" node ../examples/install-dashboards.mjs

verify-workspace:
	WORKSPACE_PORT="$(WORKSPACE_PORT)" node web/verify-workspace.mjs

.PHONY: test-products
test-products:
	$(MAKE) -C .. test-products
