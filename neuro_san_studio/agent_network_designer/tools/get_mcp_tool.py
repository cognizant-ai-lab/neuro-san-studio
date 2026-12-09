# Copyright © 2025-2026 Cognizant Technology Solutions Corp, www.cognizant.com.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# END COPYRIGHT

import asyncio
import logging
import os
from math import isfinite
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool
from neuro_san.interfaces.coded_tool import CodedTool
from neuro_san.internals.run_context.langchain.mcp.langchain_mcp_adapter import LangChainMcpAdapter
from neuro_san.internals.run_context.langchain.mcp.mcp_servers_info_restorer import McpServersInfoRestorer

from neuro_san_studio import mcp as _mcp_pkg
from neuro_san_studio.agent_network_designer.common.and_logger import AndLogger
from neuro_san_studio.agent_network_designer.common.mcp_header_hygiene import McpHeaderHygiene
from neuro_san_studio.agent_network_designer.common.mcp_servers_load import McpServersLoad
from neuro_san_studio.agent_network_designer.common.shared_process_cache import SharedProcessCache

# Path to the mcp_info.hocon shipped inside the neuro_san_studio package.
# Resolved via the imported package's __file__ so it works both in-repo and
# after `pip install` on every platform. Mirrors run.py.
BUNDLED_MCP_INFO_FILE: Path = Path(_mcp_pkg.__file__).parent / "mcp_info.hocon"

# The list of MCP servers the designer offers, shipped next to mcp_info.hocon.
BUNDLED_DESIGNER_MCP_INFO_FILE: Path = Path(_mcp_pkg.__file__).parent / "agent_network_designer_mcp_info.hocon"

# Default cap on how long one MCP server may take to answer a tool listing
# (see _mcp_tools_fetch_timeout_seconds for the env-var override). The
# listings are fetched by a process-wide shared load, so without a cap a
# single hung server would stall every conversation's get_mcp_tool call
# (previously it only stalled the one conversation doing the fetch). A slow
# server is logged, omitted from this round's result, and retried after the
# TTL window. The cap bounds the listing attempt itself, not the whole
# stall: cancelling a timed-out fetch awaits the MCP client's teardown,
# which talks to the same unresponsive server under the HTTP client's own,
# much longer timeouts — bounding that too needs a fix in the MCP client,
# not here.
DEFAULT_MCP_TOOLS_FETCH_TIMEOUT_SECONDS: float = 30.0

# Default for how long fetched tool listings may be served before being
# re-fetched (see _mcp_tools_ttl_seconds for the env-var override).
DEFAULT_MCP_TOOLS_TTL_SECONDS: float = 300.0

logger = AndLogger(logging.getLogger(__name__))


class GetMcpTool(CodedTool):
    """
    CodedTool implementation which provides a way to get tool definition from given MCP servers.

    Two sources of servers:

    * agent_network_designer_mcp_info.hocon (AGENT_NETWORK_DESIGNER_MCP_INFO_FILE)
      — the servers the designer offers. A server's "tools" list there limits
      which of its tools are listed; without one, all of them are. These
      listings are cached process-wide.
    * sly_data["http_headers"] — per-conversation auth headers injected by
      an OAuth-capable client. nsflow injects a fresh Authorization header
      for EVERY connected MCP server when the chat target is the Agent
      Network Designer (its NSFLOW_WAND_NAME), and the designer network
      forwards http_headers downstream to this tool's network. These
      listings are fetched per call and never cached process-wide, because
      the headers belong to one conversation.

    mcp_info.hocon (MCP_SERVERS_INFO_FILE) is still read for the servers that
    keep their auth server-side; see get_mcp_servers.
    """

    # TODO: This duplicates NeuroSanRunner._resolve_mcp_info_file in
    # neuro_san_studio/commands/run.py. Refactor so run.py calls this method
    # instead of maintaining its own copy.
    @staticmethod
    def get_mcp_info_file() -> str:
        """Resolve the mcp_info.hocon path at call time.

        Precedence (mirrors NeuroSanRunner._resolve_mcp_info_file):
          1. MCP_SERVERS_INFO_FILE env var (used verbatim if non-empty).
          2. <cwd>/mcp/mcp_info.hocon if it exists (what `init` scaffolds).
          3. The mcp_info.hocon bundled in the neuro_san_studio package.
        """
        env_value = os.getenv("MCP_SERVERS_INFO_FILE")
        if env_value:
            return env_value
        try:
            scaffolded = Path.cwd() / "mcp" / "mcp_info.hocon"
            if scaffolded.is_file():
                return str(scaffolded)
        except OSError:
            # Path.cwd() raises when the working directory has been deleted
            # out from under the process. This resolver runs inside
            # fingerprint probes, which must not raise, so fall through to
            # the bundled file instead.
            pass
        return str(BUNDLED_MCP_INFO_FILE)

    @staticmethod
    def get_designer_mcp_info_file() -> str:
        """
        Resolve the file listing the MCP servers the designer offers.

        :return: The AGENT_NETWORK_DESIGNER_MCP_INFO_FILE env var, or the bundled
                agent_network_designer_mcp_info.hocon when it is unset or empty.
        """
        return os.getenv("AGENT_NETWORK_DESIGNER_MCP_INFO_FILE") or str(BUNDLED_DESIGNER_MCP_INFO_FILE)

    @staticmethod
    def _mcp_info_fingerprint() -> tuple[str, tuple[int, int] | None]:
        """
        Freshness probe for the shared MCP-servers cache (see
        SharedProcessCache): the cached list is served only while this value
        is unchanged. Unlike the designer manifest there is no time bucket:
        mcp_info.hocon is a plain config file with no `include`s and nothing
        writes it at runtime, so the two components cover everything the
        probe can see —

        * the resolved path — an env-var change or the cwd-scaffolded file
          appearing takes effect on the next read;
        * the file's modification_time and size — an edit that changes either
          one invalidates immediately, and a missing file (None) self-heals the
          moment it appears. A rewrite in the same timestamp tick as the last
          read is seen only when it changes the file's size.

        Two changes are invisible to this probe: HOCON `${...}` references
        inside the file resolve against the environment at parse time, so
        changing THOSE env vars alters the parse result without touching
        the path or the file; and LangChainMcpAdapter keeps its own copy of the
        servers info, frozen at its first load — a file edit refreshes
        which URLs this class serves, but not the connection details the
        adapter already latched. Both heal on process restart (or on the
        next file edit, for the first).

        :return: (path, (modification_time_ns, size) or None) tuple, from
                SharedProcessCache.file_fingerprint.
        """
        return SharedProcessCache.file_fingerprint(GetMcpTool.get_mcp_info_file())

    @staticmethod
    def _designer_mcp_info_fingerprint() -> tuple[str, tuple[int, int] | None]:
        """
        Freshness probe for the shared designer MCP servers cache: the resolved
        path plus the file's modification_time and size, so an edit or a
        changed env var takes effect on the next read.

        :return: (path, (modification_time_ns, size) or None) tuple, from
                SharedProcessCache.file_fingerprint.
        """
        return SharedProcessCache.file_fingerprint(GetMcpTool.get_designer_mcp_info_file())

    @staticmethod
    def _load_mcp_servers() -> McpServersLoad:
        """
        Loader for the shared MCP-servers list (runs inside
        SharedProcessCache, off the event loop when reached via aget()).

        :return: A McpServersLoad. A missing, unreadable, or unparseable
                file returns an empty URL list, which IS published: the
                fingerprint self-heals it — the file appearing or being
                edited changes the fingerprint — so nothing can pin an empty
                list past the next edit to the file itself. A fix that only
                changes the file's permissions is not seen, and neither are
                env-var references INSIDE the file (see _mcp_info_fingerprint).
        """
        mcp_info_file: str = GetMcpTool.get_mcp_info_file()
        logger.info("MCP servers info file: %s", mcp_info_file)

        servers: list[str] = []
        loaded_ok: bool = True
        try:
            # McpServersInfoRestorer is constructed with must_exist=False, so
            # a missing file comes back as None rather than an exception.
            info: dict[str, Any] = McpServersInfoRestorer().restore(file_reference=mcp_info_file)
            if info is None:
                # Servers supplied per-conversation via sly_data http_headers
                # (if any) are unaffected — only the file half is empty. A
                # missing file is an authoritative empty (loaded_ok stays
                # True): there genuinely are no file-configured servers.
                logger.warning(
                    "MCP servers info file not found at %s. No file-configured MCP servers will be used.",
                    mcp_info_file,
                )
                info = {}
            servers = list(info.keys())
        except (OSError, ValueError) as error:
            # neuro-san re-wraps HOCON parse errors as ValueError; OSError
            # covers a file that exists but cannot be read (permissions, I/O
            # failure). Neither may escape: a loader exception would fail
            # every caller sharing this load, when the healthy answer is
            # simply "no file-configured MCP servers right now". But flag the
            # load as FAILED (not an authoritative empty) so a caller that
            # persists a network can tell "no file servers" from "the set is
            # unknown" and avoid baking a wrong schema (get_mcp_servers_load).
            logger.warning("Failed to read MCP servers info file %s: %s", mcp_info_file, error)
            loaded_ok = False
        return McpServersLoad(servers, loaded_ok)

    # Process-wide cache of the MCP server URLs parsed from mcp_info.hocon.
    # Previously cached per sly_data scope, so a server handling N concurrent
    # conversations re-parsed the same HOCON N times, on the event loop.
    # The fingerprint (path, modification_time and size) picks up env-var changes and file
    # edits immediately; there is no time bucket because nothing changes this file
    # at runtime. Per-conversation servers from sly_data http_headers are
    # deliberately NOT part of this cache — they belong to one conversation.
    # Locking, publish ordering, and the async once-gate live in
    # SharedProcessCache; access goes through the class by name (not cls) so
    # a hypothetical subclass shares the one cache instead of splitting it.
    _shared_mcp_servers_cache: SharedProcessCache[McpServersLoad] = SharedProcessCache(
        loader=_load_mcp_servers, fingerprint=_mcp_info_fingerprint
    )

    @staticmethod
    def _load_designer_mcp_servers() -> dict[str, list[str]]:
        """
        Loader for the shared list of servers the designer offers, read from
        AGENT_NETWORK_DESIGNER_MCP_INFO_FILE (runs inside SharedProcessCache,
        off the event loop when reached via aget()).

        :return: dict mapping each server URL to the tools to list from it; an
                empty list means all of them. A missing, unreadable, or
                unparseable file gives an empty dict, which is published until
                the file changes.
        """
        designer_mcp_info_file: str = GetMcpTool.get_designer_mcp_info_file()
        logger.info("Designer MCP servers file: %s", designer_mcp_info_file)
        try:
            # McpServersInfoRestorer is constructed with must_exist=False, so
            # a missing file comes back as None rather than an exception.
            info: dict[str, Any] | None = McpServersInfoRestorer().restore(file_reference=designer_mcp_info_file)
        except (OSError, ValueError) as error:
            logger.warning("Failed to read the designer MCP servers file %s: %s", designer_mcp_info_file, error)
            return {}
        if info is None:
            logger.warning(
                "Designer MCP servers file not found at %s, so it lists no MCP servers.", designer_mcp_info_file
            )
            return {}
        servers: dict[str, list[str]] = {}
        for url, entry in info.items():
            tools: Any = entry.get("tools", []) if isinstance(entry, dict) else None
            if not isinstance(tools, list):
                logger.warning(
                    'The entry for %s in %s has no valid "tools" list, so the designer shows all of its tools.',
                    url,
                    designer_mcp_info_file,
                )
                tools = []
            servers[url] = list(tools)
        return servers

    # Process-wide cache of the servers the designer offers and their "tools"
    # lists, parsed from its own file. Same fingerprint rule and access
    # pattern as the cache above.
    _shared_designer_mcp_servers_cache: SharedProcessCache[dict[str, list[str]]] = SharedProcessCache(
        loader=_load_designer_mcp_servers, fingerprint=_designer_mcp_info_fingerprint
    )

    @staticmethod
    def _mcp_tools_fetch_timeout_seconds() -> float | None:
        """
        :return: Cap in seconds on one MCP server's tool-listing fetch, from
                the AGENT_NETWORK_DESIGNER_MCP_TOOLS_FETCH_TIMEOUT_SECONDS
                env var (default 30) — the escape hatch for servers that
                legitimately need longer than the default to answer, which
                the pre-cache code (no cap at all) tolerated. <= 0 removes
                the cap entirely (returned as None, what asyncio.wait_for
                takes for "no timeout"), restoring that old behavior at the
                cost of letting one hung server stall the shared load. An
                unparseable or non-finite value falls back to the default.
        """
        raw: str = os.getenv("AGENT_NETWORK_DESIGNER_MCP_TOOLS_FETCH_TIMEOUT_SECONDS", "")
        try:
            timeout: float = float(raw) if raw else DEFAULT_MCP_TOOLS_FETCH_TIMEOUT_SECONDS
        except ValueError:
            timeout = DEFAULT_MCP_TOOLS_FETCH_TIMEOUT_SECONDS
        if not isfinite(timeout):
            timeout = DEFAULT_MCP_TOOLS_FETCH_TIMEOUT_SECONDS
        return None if timeout <= 0 else timeout

    @staticmethod
    def _mcp_tools_ttl_seconds() -> float:
        """
        :return: How long the shared tool-descriptions mapping may be served
                before the listings are re-fetched from the MCP servers, from
                the AGENT_NETWORK_DESIGNER_MCP_TOOLS_TTL_SECONDS env var
                (default 300). Unlike the file-backed caches there is no
                local change to observe — the servers are external and their
                tool sets can change (or an outage can end) without any local
                signal — so a TTL is the freshness mechanism, and it doubles
                as the recovery bound after a failed or partial fetch.
                <= 0 disables time-based refresh entirely: the listings are
                fetched once and only an edit to the designer's list refreshes
                them. An unparseable or non-finite value falls back to the
                default (nan and inf would otherwise silently freeze the
                time bucket). A positive value is clamped to at least twice
                the per-server fetch cap: a TTL shorter than one fetch means
                every fill is already stale by the time it publishes, so no
                call is ever served warm and every call re-fetches every
                server — a permanent fetch storm instead of a cache.
        """
        raw: str = os.getenv("AGENT_NETWORK_DESIGNER_MCP_TOOLS_TTL_SECONDS", "")
        try:
            ttl: float = float(raw) if raw else DEFAULT_MCP_TOOLS_TTL_SECONDS
        except ValueError:
            ttl = DEFAULT_MCP_TOOLS_TTL_SECONDS
        if not isfinite(ttl):
            ttl = DEFAULT_MCP_TOOLS_TTL_SECONDS
        if ttl <= 0:
            return ttl
        fetch_cap: float | None = GetMcpTool._mcp_tools_fetch_timeout_seconds()
        if fetch_cap is None:
            # With the cap disabled a fetch is unbounded, so no clamp can
            # guarantee anything; twice the default cap is the best effort.
            fetch_cap = DEFAULT_MCP_TOOLS_FETCH_TIMEOUT_SECONDS
        return max(ttl, 2 * fetch_cap)

    @staticmethod
    def _mcp_tools_fingerprint() -> tuple[str, tuple[int, int] | None, float, int]:
        """
        Freshness probe for the shared tool-descriptions cache: the
        designer-list fingerprint (so an edit to the designer's list refreshes
        the listings immediately) plus the TTL and a time bucket that rolls
        once per TTL window (see _mcp_tools_ttl_seconds; frozen when TTL <= 0).
        The TTL value itself rides along because bucket numbers from
        different TTL regimes are not comparable — after an env-var change,
        bucket N under the new TTL can collide with bucket N under the old
        one and revive a stale entry; carrying the TTL makes any change to
        it an immediate miss instead.

        :return: (path, (modification_time_ns, size) or None, ttl, time bucket) tuple.
        """
        ttl: float = GetMcpTool._mcp_tools_ttl_seconds()
        return GetMcpTool._designer_mcp_info_fingerprint() + (ttl, SharedProcessCache.time_bucket(ttl))

    @staticmethod
    async def _fetch_tool_descriptions(
        server: str,
        fetch_timeout: float | None,
        headers: dict[str, str] | None = None,
        allowed_tools: list[str] | None = None,
    ) -> tuple[str, str | None]:
        """
        Fetch one MCP server's tool listing and flatten it into a
        description string. Runs both on the private event loop of the
        shared loader (the designer's servers, headers=None — the adapter
        resolves connection details from its own copy of the servers info,
        loaded once per process; see _mcp_info_fingerprint) and on the
        server's event loop for the per-conversation sly_data path
        (headers=the conversation's per-URL header dict, which overrides
        any file-configured headers, mirroring runtime precedence).

        :param server: The MCP server URL.
        :param fetch_timeout: Per-server cap in seconds, or None for no cap
                (see _mcp_tools_fetch_timeout_seconds).
        :param headers: Optional HTTP headers for the MCP requests. Holds
                token material when set — never log it.
        :param allowed_tools: The tools to list from the server; an empty list
                means all of them. None leaves the choice to neuro-san, which
                uses the server's "tools" list in mcp_info.hocon, or all tools.
        :return: (server, newline-joined tool descriptions) on success,
                (server, None) on any failure — this never raises, so one
                broken server cannot take out the whole gathered batch. A
                stale or revoked token is just such a failure: its server
                is dropped from this round's listing (attempt-and-drop).
        """
        logger.info("MCP Server: %s", server)
        try:
            tools: list[BaseTool] = await asyncio.wait_for(
                LangChainMcpAdapter().get_mcp_tools(server, allowed_tools=allowed_tools, headers=headers),
                timeout=fetch_timeout,
            )
            logger.info("Successfully loaded the following tools: %s", str(tools))
            # Flatten the descriptions INSIDE the try: a malformed tool
            # (description None or missing) must degrade to this one
            # server's failure, not escape the gather and fail the load
            # for every server.
            description: str = ""
            for tool in tools:
                description += tool.description + "\n"
        except Exception as error:  # pylint: disable=broad-exception-caught
            # Broad on purpose: this is a shared load, so one bad server
            # (ExceptionGroup out of the MCP client, TimeoutError from the
            # cap above, connection errors, ...) must not take out every
            # conversation's listing of the healthy servers. This warning is
            # the only trace of a dropped server, so surface group leaves
            # (see McpHeaderHygiene.error_summary).
            # Redact the values we sent (sly_data path): a header
            # validation error echoes the raw value, which may be a token.
            summary: str = McpHeaderHygiene.redact_values(McpHeaderHygiene.error_summary(error), headers)
            logger.warning("Error: Failed to load tools from %s. %s", server, summary)
            return server, None
        return server, description

    @staticmethod
    async def _fetch_all_tool_descriptions(servers: dict[str, list[str]]) -> dict[str, str]:
        """
        Fetch the tool listing of every server the designer offers
        concurrently; the entry point of the private event loop that
        _load_mcp_tool_descriptions runs.

        :param servers: The designer's servers, each mapped to the tools to
                list from it (empty means all of them).
        :return: dict mapping each server URL that answered to its tools'
                descriptions; servers that failed are absent.
        """
        fetch_timeout: float | None = GetMcpTool._mcp_tools_fetch_timeout_seconds()
        fetches: list[Any] = []
        for server, allowed_tools in servers.items():
            fetches.append(GetMcpTool._fetch_tool_descriptions(server, fetch_timeout, allowed_tools=allowed_tools))
        # return_exceptions=False is safe here because
        # _fetch_tool_descriptions swallows its own errors.
        results = await asyncio.gather(*fetches)
        descriptions: dict[str, str] = {}
        for server, description in results:
            if description is not None:
                descriptions[server] = description
        return descriptions

    @staticmethod
    def _load_mcp_tool_descriptions() -> dict[str, str]:
        """
        Loader for the shared tool-descriptions mapping (runs inside
        SharedProcessCache, in a worker thread when reached via aget()).

        Fetches every designer server's tool listing CONCURRENTLY on a
        private event loop (asyncio.run — legal here because the loader runs
        in a worker thread, never on the server's loop). The old per-session
        code fetched sequentially, paying the sum of the servers' latencies
        per conversation; gather pays only the slowest.

        :return: dict mapping each server URL to a newline-joined string of
                its tools' descriptions. Servers that fail or time out are
                logged and omitted (matching the old per-session behavior),
                and the partial — possibly empty — result IS published: the
                entry self-expires via the TTL bucket, so an outage cannot
                poison the process beyond one window, and publishing
                prevents a per-call fetch storm during it.
        :raises RuntimeError: when servers are configured but EVERY fetch
                failed AND time-based refresh is disabled (TTL <= 0, frozen
                bucket). Publishing that all-failed result would pin it
                until an edit to the designer's list or a process restart —
                the outage's recovery is invisible to the frozen fingerprint —
                so nothing is published and the next call retries instead.
                Same failure shape, same remedy as the external network
                descriptions filler's all-empty guard.
        """
        # Already in a worker thread here, so the blocking get() is fine.
        servers: dict[str, list[str]] = GetMcpTool._shared_designer_mcp_servers_cache.get()
        descriptions: dict[str, str] = asyncio.run(GetMcpTool._fetch_all_tool_descriptions(servers))
        if servers and not descriptions and GetMcpTool._mcp_tools_ttl_seconds() <= 0:
            raise RuntimeError(
                f"all {len(servers)} MCP tool-listing fetches failed and time-based refresh is disabled; "
                "treating as a failed load"
            )
        return descriptions

    # Process-wide cache of the {server URL: tool descriptions} mapping
    # fetched from the servers the designer offers. Previously
    # cached per sly_data scope, so every conversation paid the full network
    # round-trip to every server (sequentially). The sources are external
    # servers with no local change signal, so freshness is time-based: the
    # fingerprint reuses the designer list's (path, modification_time and size) probe
    # — an edit to the list refreshes immediately — plus a TTL bucket (default
    # 300s, see _mcp_tools_ttl_seconds) that bounds both staleness and how
    # long a failed fetch's empty/partial result can be served. (With
    # time-based refresh disabled, an all-failed fetch raises instead of
    # publishing — see the loader.) Listings for per-conversation sly_data
    # servers are deliberately NOT cached here: their auth headers belong to
    # one conversation, and a process-wide entry would serve one user's
    # authenticated listing to every other (see
    # _fetch_sly_data_tool_descriptions). Locking, publish ordering, and the
    # async once-gate live in SharedProcessCache; access goes through the
    # class by name (not cls) so a hypothetical subclass shares the one
    # cache instead of splitting it.
    _shared_mcp_tool_descriptions_cache: SharedProcessCache[dict[str, str]] = SharedProcessCache(
        loader=_load_mcp_tool_descriptions, fingerprint=_mcp_tools_fingerprint
    )

    @classmethod
    def clear_shared_mcp_servers_for_testing(cls):
        """
        Reset the process-wide MCP-servers cache. For test isolation only.

        Production code must never call this — staleness is already bounded
        by the fingerprint. Tests call it (via tests/conftest.py) so a list
        loaded under one test's MCP_SERVERS_INFO_FILE state cannot leak into
        later tests. Living here rather than in conftest keeps all the
        singleton policy in this one class.
        """
        GetMcpTool._shared_mcp_servers_cache.clear_for_testing()

    @classmethod
    def clear_shared_designer_mcp_servers_for_testing(cls) -> None:
        """
        Reset the process-wide designer MCP servers cache. For test isolation
        only — see clear_shared_mcp_servers_for_testing.
        """
        GetMcpTool._shared_designer_mcp_servers_cache.clear_for_testing()

    @classmethod
    def clear_shared_mcp_tool_descriptions_for_testing(cls):
        """
        Reset the process-wide tool-descriptions cache. For test isolation
        only — see clear_shared_mcp_servers_for_testing.
        """
        GetMcpTool._shared_mcp_tool_descriptions_cache.clear_for_testing()

    @staticmethod
    async def get_mcp_servers() -> list[str]:
        """
        Get the list of MCP server URLs from mcp_info.hocon.

        Used by callers that need the servers whose auth is server-side,
        such as the client-token check; the servers the designer offers come
        from get_designer_mcp_servers. Reads only the config file, not the
        servers — and at most once per process per config change, off the
        event loop, shared by concurrent cold callers. Per-conversation
        servers supplied via sly_data http_headers are not included: callers
        that need those too union this list with sly_data_http_header_urls(sly_data).

        :return: List of MCP server URLs, or an empty list if the file is
                missing or fails to parse (see the loader for the
                self-healing semantics). The returned list is a copy, so
                callers may mutate it without corrupting the shared cache.
                Callers that PERSIST a network want get_mcp_servers_load
                instead, so a broken file (unknown set) is not mistaken for
                "no file servers".
        """
        return (await GetMcpTool.get_mcp_servers_load()).urls

    @staticmethod
    async def get_mcp_servers_load() -> McpServersLoad:
        """
        Like get_mcp_servers, but also reports whether mcp_info.hocon was
        actually read: loaded_ok is False when the file exists yet could
        not be read or parsed, as opposed to urls == [] with loaded_ok True
        for a genuinely missing or empty file.

        The file-vs-client classification ("a sly_data server not in the
        file list is client-token") is only sound when the file list is
        complete. When the file failed to load, the set is unknown, so a
        caller that persists a network checks loaded_ok to decline emitting
        a client-token sly_data_schema rather than bake a wrong one from an
        incomplete list (see AgentNetworkPersistenceMiddleware).

        :return: The load result. urls is a fresh copy, so callers may
                mutate it without corrupting the shared cache.
        """
        load: McpServersLoad = await GetMcpTool._shared_mcp_servers_cache.aget()
        return McpServersLoad(list(load.urls), load.loaded_ok)

    @staticmethod
    async def get_designer_mcp_servers() -> list[str]:
        """
        Get the MCP server URLs the designer offers, from its own list
        (AGENT_NETWORK_DESIGNER_MCP_INFO_FILE). The file is read at most once
        per process per change to it, off the event loop. Per-conversation
        servers supplied via sly_data http_headers are not included.

        :return: List of MCP server URLs, or an empty list if the file is
                missing or fails to parse. The returned list is a copy, so
                callers may mutate it without corrupting the shared cache.
        """
        servers: dict[str, list[str]] = await GetMcpTool._shared_designer_mcp_servers_cache.aget()
        return list(servers.keys())

    @staticmethod
    def sly_data_http_header_urls(sly_data: dict[str, Any] | None) -> list[str]:
        """
        Get the MCP server URLs a conversation supplies auth headers for.

        These come from sly_data["http_headers"], the per-URL header dicts
        an OAuth-capable client injects (nsflow injects one for every
        connected server when chatting with the Agent Network Designer; the
        designer's allow.to_downstream forwards the key to this network).

        Only well-formed http(s) URLs (see McpHeaderHygiene.usable_server_url)
        that carry at least one usable header (a legal header name with a
        non-blank string value — see McpHeaderHygiene.usable_header_names)
        are returned; everything else is skipped rather than raising, since
        chat clients control this input. That covers a missing/non-dict
        http_headers; a key that is not a string, not http(s), or not a
        well-formed URL — control characters that would forge log lines,
        userinfo, a missing host — which must never become a fetch target,
        a log line, or an accepted URL-validation reference; a non-dict
        header value; and a header-less or blank-valued entry (which
        supplies no credential to fetch with, declare, or gate on).

        :param sly_data: The conversation's sly_data (may be None).
        :return: URLs in first-appearance order. Values are URLs only — no
                header material leaves this function.
        """
        http_headers: Any = sly_data.get("http_headers") if isinstance(sly_data, dict) else None
        if not isinstance(http_headers, dict):
            return []
        urls: list[str] = []
        for url, headers in http_headers.items():
            if not McpHeaderHygiene.usable_server_url(url):
                continue
            if not isinstance(headers, dict) or not McpHeaderHygiene.usable_header_names(headers):
                continue
            urls.append(url)
        return urls

    @staticmethod
    async def _fetch_sly_data_tool_descriptions(
        sly_data: dict[str, Any], exclude: set[str], designer_servers: dict[str, list[str]]
    ) -> dict[str, str]:
        """
        Fetch tool listings for the conversation's sly_data http_headers
        servers, concurrently, on the caller's event loop.

        Deliberately NOT cached process-wide: the headers are one
        conversation's credentials (nsflow refreshes them every message),
        and a shared cache entry would serve one user's authenticated
        listing to every other conversation. The editor LLM calls
        get_mcp_tool once per conversation, so the per-call cost is one
        bounded concurrent fetch round.

        :param sly_data: The conversation's sly_data; http_headers holds
                token material — never log it.
        :param exclude: URLs to skip — the servers mcp_info.hocon
                configures, whose auth is a server-side concern. Skipping them
                also keeps a stale client header from displacing working
                file-side auth.
        :param designer_servers: The designer's servers and their "tools"
                lists, so a server on that list keeps its list here too.
        :return: dict mapping each answering server URL to its tools'
                descriptions; servers that failed are absent
                (attempt-and-drop, same as the shared path).
        """
        urls: list[str] = []
        for url in GetMcpTool.sly_data_http_header_urls(sly_data):
            if url not in exclude:
                urls.append(url)
        if not urls:
            return {}
        http_headers: dict[str, Any] = sly_data["http_headers"]
        fetch_timeout: float | None = GetMcpTool._mcp_tools_fetch_timeout_seconds()
        # Headers are sanitized per URL first (see
        # McpHeaderHygiene.sanitized_headers) so a malformed header can
        # neither raise a value-bearing error nor reach a log.
        fetches: list[Any] = []
        for url in urls:
            fetches.append(
                GetMcpTool._fetch_tool_descriptions(
                    url,
                    fetch_timeout,
                    McpHeaderHygiene.sanitized_headers(url, http_headers[url]),
                    allowed_tools=designer_servers.get(url),
                )
            )
        # return_exceptions=False is safe here because
        # _fetch_tool_descriptions swallows its own errors.
        results = await asyncio.gather(*fetches)
        descriptions: dict[str, str] = {}
        for server, description in results:
            if description is not None:
                descriptions[server] = description
        return descriptions

    @staticmethod
    async def get_mcp_tool_descriptions() -> dict[str, str]:
        """
        Get the {server URL: tool descriptions} mapping for the servers the
        designer offers, fetching from the MCP servers at most once per
        process per TTL window (or change to the designer's list), off the
        event loop, shared by concurrent cold callers.

        :return: dict mapping each server URL to a newline-joined string of
                its tools' descriptions; servers that failed this round are
                absent (retried after the TTL window). An empty dict when no
                servers are configured — or, with time-based refresh
                disabled, when every fetch failed: that result is degraded
                per-call rather than published (see the loader), so the
                next call retries. The returned dict is a copy, so callers
                may mutate it without corrupting the shared cache.
        """
        try:
            return dict(await GetMcpTool._shared_mcp_tool_descriptions_cache.aget())
        except RuntimeError as error:
            # The loader refused to publish an all-failed result (frozen
            # TTL). Degrade to an empty dict for THIS call only — nothing
            # was published, so the next call retries immediately.
            logger.warning("MCP tool-listing fetch failed; returning no MCP tools for this call: %s", error)
            return {}

    async def async_invoke(self, args: dict[str, Any], sly_data: dict[str, Any]) -> str:
        """
        :param args: An argument dictionary whose keys are the parameters
                to the coded tool and whose values are the values passed for them
                by the calling agent.  This dictionary is to be treated as read-only.

                The argument dictionary expects the following keys:
                    None

        :param sly_data: A dictionary whose keys are defined by the agent hierarchy,
                but whose values are meant to be kept out of the chat stream.

                This dictionary is largely to be treated as read-only.
                It is possible to add key/value pairs to this dict that do not
                yet exist as a bulletin board, as long as the responsibility
                for which coded_tool publishes new entries is well understood
                by the agent chain implementation and the coded_tool implementation
                adding the data is not invoke()-ed more than once.

                Keys expected for this implementation are:
                    "http_headers" (optional): {MCP server URL: {header: value}}
                    per-conversation auth headers injected by an OAuth-capable
                    client (see sly_data_http_header_urls). Absent for clients
                    that inject nothing — the listing then covers only the
                    designer's servers.

        :return:
            In case of successful execution:
                a string rendering of the dictionary that maps each MCP
                server URL to the descriptions of the tools it provides —
                the union of the designer's servers (shared, cached) and
                the conversation's sly_data servers (fetched per call).
            otherwise:
                servers that failed to respond are omitted from that
                dictionary; "{}" if none responded or none are configured.
        """

        # Get tool list from MCP servers
        logger.info(">>>>>>>>>>>>>>>>>>>Getting Tool Definition from MCP Servers>>>>>>>>>>>>>>>>>>>")

        file_descriptions: dict[str, str] = await self.get_mcp_tool_descriptions()
        # Exclude by the configured server list, not by which servers
        # answered: a file server whose shared fetch failed stays a
        # server-side concern — retrying it with a client header would let
        # a stale token mask (or briefly "fix") a config problem. A server
        # mcp_info.hocon configures but the designer's list leaves out stays
        # out, even when the client sends a header for it.
        file_servers: set[str] = set(await self.get_mcp_servers())
        designer_servers: dict[str, list[str]] = await GetMcpTool._shared_designer_mcp_servers_cache.aget()
        client_descriptions: dict[str, str] = await self._fetch_sly_data_tool_descriptions(
            sly_data, exclude=file_servers, designer_servers=designer_servers
        )
        return str({**file_descriptions, **client_descriptions})
