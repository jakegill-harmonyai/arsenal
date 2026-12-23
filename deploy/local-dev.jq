.version += "-local.1"
| (.components[] | select(.name == "workspace")).ingress = {
    host: "workspace.localhost",
    path: "/",
    allow: ["172.26.0.0/16", "10.42.0.0/16"]
  }
