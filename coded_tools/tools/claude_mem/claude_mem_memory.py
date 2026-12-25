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

"""Opt-in Claude-Mem CodedTool for cross-session progressive-disclosure memory."""

import asyncio
import logging
import os
from typing import Any

from neuro_san.interfaces.coded_tool import CodedTool

from coded_tools.tools.claude_mem.claude_mem_client import DEFAULT_WORKER_URL
from coded_tools.tools.claude_mem.claude_mem_client import HOSTED_STREAMABLE_HTTP_MCP
from coded_tools.tools.claude_mem.claude_mem_client import LOCAL_STDIO_MCP
from coded_tools.tools.claude_mem.claude_mem_client import ClaudeMemClient

logger = logging.getLogger(__name__)


class ClaudeMemMemory(CodedTool):
    """
    Opt-in CodedTool bridging Neuro SAN Studio agents to Claude-Mem (:37777).

    Supports progressive disclosure (search / semantic_context -> timeline ->
    get_observations with countAccess=false), opt-in redacted memory saves,
    health checks, and pinned MCP presets without unsolicited network calls.
    """

    def __init__(
        self,
        worker_url: str | None = None,
        project: str | None = None,
        allow_remote: bool = False,
        allow_save: bool = False,
    ) -> None:
        """Configure optional defaults without performing any network calls."""
        self.default_worker_url = worker_url
        self.default_project = project
        self.default_allow_remote = bool(allow_remote)
        self.default_allow_save = bool(allow_save)

    def _build_client(self, args: dict[str, Any], sly_data: dict[str, Any]) -> ClaudeMemClient:
        """Build a validated ClaudeMemClient using sly_data for sensitive overrides."""
        # NOTE: sly_data may contain auth tokens or worker policy flags; never log it.
        sly = sly_data if isinstance(sly_data, dict) else {}
        allow_remote = bool(sly.get("claude_mem_allow_remote", sly.get("allow_remote", self.default_allow_remote)))
        if "claude_mem_allow_save" in sly:
            allow_save = bool(sly.get("claude_mem_allow_save"))
        elif "allow_save" in sly:
            allow_save = bool(sly.get("allow_save"))
        elif args.get("allow_save") is not None:
            allow_save = bool(args.get("allow_save"))
        else:
            allow_save = self.default_allow_save
        worker_url = (
            sly.get("claude_mem_worker_url")
            or sly.get("worker_url")
            or args.get("worker_url")
            or self.default_worker_url
            or os.getenv("CLAUDE_MEM_WORKER_URL")
            or DEFAULT_WORKER_URL
        )
        project = (
            args.get("project")
            or sly.get("claude_mem_project")
            or sly.get("project")
            or self.default_project
            or os.getenv("CLAUDE_MEM_PROJECT")
        )
        token = sly.get("claude_mem_token") or sly.get("token") or os.getenv("CLAUDE_MEM_TOKEN")
        return ClaudeMemClient(
            worker_url=worker_url,
            project=project,
            token=token,
            allow_remote=allow_remote,
            allow_save=allow_save,
        )

    def _dispatch_recall(self, client: ClaudeMemClient, args: dict[str, Any]) -> dict[str, Any]:
        """Run 3-step progressive disclosure (search/semantic -> timeline -> batch)."""
        query = str(args.get("query") or "")
        project = args.get("project")
        limit = args.get("limit")
        use_semantic = bool(args.get("semantic", False))
        if use_semantic:
            search_res = client.semantic_context(query=query, project=project, limit=limit)
        else:
            search_res = client.search(
                query=query,
                project=project,
                obs_type=args.get("obs_type"),
                result_type=args.get("result_type"),
                limit=limit,
            )
        if not search_res.get("ok"):
            return search_res

        ids = client.extract_observation_ids(search_res.get("data"))
        timeline_res: dict[str, Any] | None = None
        if args.get("include_timeline") and ids:
            timeline_res = client.timeline(
                project=project,
                anchor=ids[0],
                depth_before=args.get("depth_before"),
                depth_after=args.get("depth_after"),
            )
            for timeline_id in timeline_res.get("ids") or []:
                if timeline_id not in ids:
                    ids.append(timeline_id)

        batch_res = client.get_observations(ids=ids, project=project)
        return {
            "ok": batch_res.get("ok", True),
            "offline": batch_res.get("offline", False),
            "project": search_res.get("project"),
            "search": search_res.get("data"),
            "timeline": timeline_res.get("data") if timeline_res else None,
            "observations": batch_res.get("observations", []),
        }

    def _dispatch_action(
        self,
        client: ClaudeMemClient,
        action: str,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        """Dispatch a validated action against ClaudeMemClient."""
        project = args.get("project")
        result: dict[str, Any] = {"ok": False, "error": f"Unsupported action '{action}'."}
        if action == "health":
            result = client.health()
        elif action == "search":
            result = client.search(
                query=str(args.get("query") or ""),
                project=project,
                obs_type=args.get("obs_type"),
                result_type=args.get("result_type"),
                limit=args.get("limit"),
            )
        elif action in {"semantic", "semantic_context", "context"}:
            result = client.semantic_context(
                query=str(args.get("query") or ""),
                project=project,
                limit=args.get("limit"),
            )
        elif action == "timeline":
            result = client.timeline(
                project=project,
                anchor=args.get("anchor"),
                query=args.get("query"),
                depth_before=args.get("depth_before"),
                depth_after=args.get("depth_after"),
            )
        elif action in {"get_observations", "observations", "batch"}:
            raw_ids = args.get("ids")
            ids = raw_ids if isinstance(raw_ids, list) else []
            result = client.get_observations(ids=ids, project=project)
        elif action == "recall":
            result = self._dispatch_recall(client, args)
        elif action in {"save", "save_memory"}:
            raw_allow_save = args.get("allow_save")
            allow_save_arg = bool(raw_allow_save) if raw_allow_save is False else None
            result = client.save_memory(
                text=str(args.get("text") or ""),
                project=project,
                title=args.get("title"),
                obs_type=args.get("obs_type"),
                metadata=args.get("metadata"),
                allow_save=allow_save_arg,
            )
        return result

    def invoke(self, args: dict[str, Any], sly_data: dict[str, Any]) -> dict[str, Any]:
        """
        Execute an opt-in Claude-Mem action synchronously.

        :param args: Tool arguments including 'action' ('health', 'search',
            'semantic_context', 'timeline', 'get_observations', 'recall',
            'save', 'mcp_presets') and action-specific parameters.
        :param sly_data: Out-of-band session dictionary; may hold
            'claude_mem_token', 'claude_mem_worker_url', 'claude_mem_project',
            'claude_mem_allow_remote', or 'claude_mem_allow_save'. Never logged.
        :return: Structured dictionary response with 'ok' status and payload.
        """
        safe_args = args if isinstance(args, dict) else {}
        action = str(safe_args.get("action") or "search").strip().lower()
        if action == "mcp_presets":
            return {
                "ok": True,
                "local_stdio": dict(LOCAL_STDIO_MCP),
                "hosted_streamable_http": dict(HOSTED_STREAMABLE_HTTP_MCP),
            }

        try:
            client = self._build_client(safe_args, sly_data)
            return self._dispatch_action(client, action, safe_args)
        except ValueError as exc:
            logger.warning("ClaudeMemMemory validation error for action=%s: %s", action, exc)
            return {
                "ok": False,
                "error": str(exc),
            }

    async def async_invoke(self, args: dict[str, Any], sly_data: dict[str, Any]) -> dict[str, Any]:
        """Run blocking HTTP I/O off the event loop via asyncio.to_thread."""
        return await asyncio.to_thread(self.invoke, args, sly_data)
