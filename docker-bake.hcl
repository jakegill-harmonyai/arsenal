variable "PRODUCT_REGISTRY" {
  default = "localhost:5000"
}

variable "PRODUCT_VERSION" {
  default = "dev"
}

group "default" {
  targets = ["workspace", "mcp-api", "ontology-api", "ontology-web", "registrar-api", "registrar-web"]
}

target "workspace" {
  context   = "modules/shell"
  platforms = ["linux/amd64", "linux/arm64"]
  tags      = ["${PRODUCT_REGISTRY}/products/shell:${PRODUCT_VERSION}"]
}

target "ontology-api" {
  context   = "modules/ontology/apps/api"
  platforms = ["linux/amd64", "linux/arm64"]
  tags      = ["${PRODUCT_REGISTRY}/products/ontology-api:${PRODUCT_VERSION}"]
}

target "ontology-web" {
  context    = "modules/ontology/apps/web"
  dockerfile = "Dockerfile.hosted"
  contexts   = { "shell-sdk" = "modules/shell/apps/sdk" }
  platforms  = ["linux/amd64", "linux/arm64"]
  tags       = ["${PRODUCT_REGISTRY}/products/ontology-web:${PRODUCT_VERSION}"]
}

target "registrar-api" {
  context   = "modules/registrar/apps/api"
  platforms = ["linux/amd64", "linux/arm64"]
  tags      = ["${PRODUCT_REGISTRY}/products/registrar-api:${PRODUCT_VERSION}"]
}

target "registrar-web" {
  context    = "modules/registrar/apps/web"
  dockerfile = "Dockerfile.hosted"
  contexts   = { "shell-sdk" = "modules/shell/apps/sdk" }
  platforms  = ["linux/amd64", "linux/arm64"]
  tags       = ["${PRODUCT_REGISTRY}/products/registrar-web-hosted:${PRODUCT_VERSION}"]
}

target "mcp-api" {
  context   = "modules/mcp/apps/api"
  contexts  = { "management-sdk" = "modules/ontology/apps/sdk/management" }
  platforms = ["linux/amd64", "linux/arm64"]
  tags      = ["${PRODUCT_REGISTRY}/products/mcp-api:${PRODUCT_VERSION}"]
}
