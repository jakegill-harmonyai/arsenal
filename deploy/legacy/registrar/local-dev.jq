.version += "-local.1"
| (.components[] | select(.name == "registrar-web")).ingress = {
    host: "registrar.localhost",
    path: "/",
    allow: ["172.26.0.0/16", "10.42.0.0/16"]
  }
