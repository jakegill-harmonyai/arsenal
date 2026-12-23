variable "PRODUCT_REGISTRY" {
  default = "localhost:5000"
}

variable "PRODUCT_VERSION" {
  default = "dev"
}

group "default" {
  targets = ["ontology-api", "ontology-web"]
}

target "ontology-api" {
  context   = "."
  platforms = ["linux/amd64", "linux/arm64"]
  tags      = ["${PRODUCT_REGISTRY}/products/ontology-api:${PRODUCT_VERSION}"]
}

target "ontology-web" {
  context    = "web"
  dockerfile = "Dockerfile.hosted"
  contexts   = { shell = "../shell" }
  platforms  = ["linux/amd64", "linux/arm64"]
  tags       = ["${PRODUCT_REGISTRY}/products/ontology-web:${PRODUCT_VERSION}"]
}
