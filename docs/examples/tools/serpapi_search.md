# SerpApi Search

The **SerpApi Search** agent network is a single-agent network that answers questions from live search results on
the engine that fits the question: Google web and News, Google Maps for places, Google Shopping for prices, Google
Scholar for papers, Google Jobs, Google Flights and Google Hotels, Amazon and YouTube. It connects to the hosted
SerpApi MCP server, whose one `search` tool takes the engine as an argument, and whose `extract` tool reads a page
when a search result is not enough.

---

## File

[serpapi\_search.hocon](../../../registries/tools/serpapi_search.hocon)

---

## Prerequisites

The network is disabled by default because it needs an API key.

1. Sign up at [https://serpapi.com/users/sign\_up?plan=free](https://serpapi.com/users/sign_up?plan=free). The free
   plan includes 250 searches per month.
2. Get your API key at [https://serpapi.com/manage-api-key](https://serpapi.com/manage-api-key) and set it using the
   `SERPAPI_API_KEY` environment variable.
3. Uncomment the SerpApi entry in [mcp\_info.hocon](../../../neuro_san_studio/mcp/mcp_info.hocon), which sends the
   key as an `Authorization: Bearer` header.
4. Set `"tools/serpapi_search.hocon"` to `true` in [manifest.hocon](../../../registries/tools/manifest.hocon).

Only successful searches count toward the monthly searches; cached and failed searches are free. Each page that
`extract` reads also counts as one search.

---

## Architecture Overview

### Frontman Agent: serpapi_searcher

- The network's single LLM agent. It picks the engine that matches the question, runs the search, and answers from
  the results with a source link for each one it uses.
- Its instructions list the parameter names for each engine it uses, such as `k` rather than `q` for Amazon and
  `departure_id`, `arrival_id` and `outbound_date` for Google Flights. The server publishes these names as MCP
  resources, but neuro-san does not read MCP resources, so they have to be in the instructions.

### Tool: SerpApi MCP server

The agent connects to `https://mcp.serpapi.com/mcp` over streamable HTTP. The `tools` list in
[mcp\_info.hocon](../../../neuro_san_studio/mcp/mcp_info.hocon) limits it to two tools:

- **`search`**: runs a search on the engine named in `params.engine`, with that engine's parameters alongside it.
  The agent sets `params.output` to `"md"`, which returns Markdown instead of JSON and uses fewer tokens.
- **`extract`**: reads a page URL and returns its content as JSON or Markdown.

Both tools take a free-form `params` object rather than a fixed list of arguments, because each engine has its own
parameters.

To use an engine that the instructions do not list, add it there with its parameter names, which are on the
engine's page under [https://serpapi.com/search-engine-apis](https://serpapi.com/search-engine-apis).

---

## Example Conversation

### Human

```text
Find the most cited papers on retrieval-augmented generation.
```

### AI (serpapi_searcher)

```text
Here are the most cited papers on retrieval-augmented generation from Google Scholar:

1. Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks (Lewis et al., 2020)
   https://arxiv.org/abs/2005.11401
2. Retrieval-Augmented Generation for Large Language Models: A Survey (Gao et al., 2023)
   https://arxiv.org/abs/2312.10997

Citation counts change daily; the numbers come from the Scholar results at the time of the search.
```

---

## Debugging Hints

- **"Missing API key" or HTTP 401**: `SERPAPI_API_KEY` is not set or is not a valid key, or the SerpApi entry in
  `mcp_info.hocon` is still commented out.
- **HTTP 429**: the account has used its monthly searches or hit its hourly limit. Check the remaining searches on
  the [SerpApi dashboard](https://serpapi.com/dashboard).
- **A tool result lists missing parameters**: the engine needs more than a query, such as the dates for Google
  Flights or Google Hotels. The agent should fill them in from the question or ask the user.
- **No results**: check that the agent used the right query parameter for the engine, `k` for Amazon or
  `search_query` for YouTube, rather than `q`.

---

## Testing

The integration fixture is
[most\_cited\_rag\_papers.hocon](../../../tests/fixtures/tools/serpapi_search/most_cited_rag_papers.hocon). It is
left out of the default `integration` run because it needs a key. After completing the prerequisites above, run it
with:

```bash
python -m pytest -s -m "integration_tools_serpapi"
```
