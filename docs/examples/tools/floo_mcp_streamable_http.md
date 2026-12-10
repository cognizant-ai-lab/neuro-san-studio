# Floo MCP Streamable HTTP

The **Floo MCP Streamable HTTP** agent network is a single-agent network that connects an LLM to the Floo MCP
server over streamable HTTP. Floo lets an agent build and run production web apps: hosting, Postgres, auth,
scheduled jobs and storage, all managed through MCP. The agent can create an app, deploy it, and report back
its URL and deploy status.

---

## File

[floo_mcp_streamable_http.hocon](../../../registries/tools/floo_mcp_streamable_http.hocon)

---

## Prerequisites

- This agent network is **disabled by default**. To use it, enable it in the `manifest.hocon` file.
- A Floo API key. Get one at [https://getfloo.com](https://getfloo.com), set it using the `FLOO_KEY`
  environment variable, and uncomment the Floo entry in
  [mcp_info.hocon](../../../neuro_san_studio/mcp/mcp_info.hocon), which sends it as an
  `Authorization: Bearer` header. Leave the entry commented out until you have a real key: the server
  rejects an invalid key.

The Floo MCP guide is at [https://getfloo.com/docs/guides/mcp](https://getfloo.com/docs/guides/mcp).

---

## Architecture Overview

### Frontman Agent: floo_app_builder

- The network's single LLM agent. It picks the Floo tool that matches the request and reports the app
  name, URL and deploy status back to the caller.
- The network is bounded by `max_steps` and `max_execution_seconds`, since creating and deploying an
  app can take several tool calls.

### Tool: Floo MCP server

The agent connects to `https://api.getfloo.com/mcp` over streamable HTTP. The server exposes tools for
creating and deploying apps and for managing the Postgres database, auth, scheduled jobs, storage,
secrets and logs behind them. No `tools` list is set in the `mcp_info.hocon` entry, so every tool the
server exposes for your connection is loaded.

---

## Debugging Hints

- **HTTP 401**: the Floo entry in `mcp_info.hocon` is uncommented but `FLOO_KEY` is not set to a valid
  Floo API key. Fix the key, or comment the entry out again.
- **The agent has no Floo tools**: check that `MCP_SERVERS_INFO_FILE` points at the `mcp_info.hocon`
  file with the Floo entry uncommented, and that the network is enabled in the manifest.
