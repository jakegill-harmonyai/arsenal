.version += "-local.1"
| (.components[] | select(.name == "mcp-api")).values.env.MCP_TARGET = "dev-local"
| (.components[] | select(.name == "workspace")).ingress = {
    host: "workspace.localhost",
    path: "/",
    allow: ["172.26.0.0/16", "10.42.0.0/16"]
  }
