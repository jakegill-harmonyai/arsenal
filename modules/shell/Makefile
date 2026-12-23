SHELL_ADDR ?= 127.0.0.1:5390

.PHONY: build demo run test image

apps/web/node_modules/.package-lock.json: apps/web/package.json apps/web/package-lock.json
	npm --prefix apps/web ci --no-audit --no-fund

build: apps/web/node_modules/.package-lock.json
	npm --prefix apps/web run build
	uv sync --locked --project apps/api

demo: build
	npm --prefix apps/web run examples
	test -f .local/application.json || cp examples/application.json .local/application.json

run: demo
	cd apps/api && SHELL_ADDR="$(SHELL_ADDR)" SHELL_CONFIG=../../.local/application.json SHELL_PRODUCTS=../../.local/products SHELL_STATE=../../.local/state.json .venv/bin/python -m src.main

test: demo
	cd apps/api && .venv/bin/ruff check src tests
	cd apps/api && .venv/bin/pytest -q
	npm --prefix apps/web run verify

image:
	docker build -t platform-shell:local .

# Workspace access is independent of the products installed on the spoke.
SPOKE_KUBECONFIG ?= $(HOME)/.config/k3d/kubeconfig-spoke.yaml
SPOKE_CONTEXT ?= k3d-spoke
WORKSPACE_PORT ?= 5391
WORKSPACE_SERVICE ?= workspace

.PHONY: workspace workspace-spoke verify-workspace
workspace workspace-spoke:
	kubectl --kubeconfig "$(SPOKE_KUBECONFIG)" --context "$(SPOKE_CONTEXT)" -n workloads port-forward --address 127.0.0.1 service/$(WORKSPACE_SERVICE) $(WORKSPACE_PORT):8080

verify-workspace:
	WORKSPACE_PORT="$(WORKSPACE_PORT)" node apps/web/verify-workspace.mjs

.PHONY: test-products
test-products:
	$(MAKE) -C ../.. test-products
