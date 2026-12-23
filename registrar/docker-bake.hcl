variable "PRODUCT_REGISTRY" {
  default = "localhost:5000"
}

variable "PRODUCT_VERSION" {
  default = "dev"
}

group "default" {
  targets = ["registrar-api", "registrar-web"]
}

target "registrar-api" {
  context   = "."
  platforms = ["linux/amd64", "linux/arm64"]
  tags      = ["${PRODUCT_REGISTRY}/products/registrar-api:${PRODUCT_VERSION}"]
}

target "registrar-web" {
  context    = "web"
  dockerfile = "Dockerfile.hosted"
  contexts   = { shell = "../shell" }
  platforms  = ["linux/amd64", "linux/arm64"]
  tags       = ["${PRODUCT_REGISTRY}/products/registrar-web-hosted:${PRODUCT_VERSION}"]
}
