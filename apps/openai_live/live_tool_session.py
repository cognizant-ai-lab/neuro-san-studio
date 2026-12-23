# Copyright © 2026 Cognizant Technology Solutions Corp, www.cognizant.com.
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
import json
import logging
from typing import Any

from aiohttp import ClientError
from aiohttp import ClientWebSocketResponse
from aiohttp import WSMsgType

from apps.openai_live.demo_tools import ASK_NEURO_SAN
from apps.openai_live.demo_tools import DemoTools
from apps.openai_live.neuro_san_client import NeuroSanClient

LOGGER = logging.getLogger(__name__)


class LiveToolSession:
    """Execute functions for one GPT-Live sideband connection."""

    def __init__(self, websocket: ClientWebSocketResponse, neuro_san: NeuroSanClient) -> None:
        """Track function calls by delegation and backend response."""
        self._websocket = websocket
        self._neuro_san = neuro_san
        self._responses: dict[str, tuple[str, dict[str, dict[str, Any]]]] = {}
        self._network_results: dict[str, str | None] = {}

    def network_results(self) -> dict[str, str | None]:
        """Return completed call IDs with the answering network or None on failure."""
        return self._network_results.copy()

    async def run(self) -> None:
        """Listen for delegated function calls until the session closes."""
        try:
            async with self._websocket:
                async for message in self._websocket:
                    if message.type == WSMsgType.TEXT:
                        event = message.json()
                        if event.get("type") == "session.closed":
                            return
                        await self.handle_event(event)
                    elif message.type == WSMsgType.ERROR:
                        LOGGER.warning("The GPT-Live tool connection failed: %s", self._websocket.exception())
        except (ClientError, OSError, TimeoutError, ValueError):
            LOGGER.exception("The GPT-Live tool connection failed")

    async def handle_event(self, event: dict[str, Any]) -> None:
        """Collect completed calls and return one batch of outputs per backend response."""
        if event.get("type") == "error":
            error = event.get("error") or event
            LOGGER.warning("GPT-Live reported a tool session error: %s", error.get("code", "unknown"))
        if event.get("type") != "response.event":
            return
        delegation_id = event.get("delegation_id")
        response_event = event.get("event")
        if not isinstance(delegation_id, str) or not isinstance(response_event, dict):
            return

        response = response_event.get("response", {})
        event_type = response_event.get("type")
        active = self._responses.get(delegation_id)
        if event_type == "response.created":
            response_id = response.get("id")
            if isinstance(response_id, str) and (active is None or active[0] != response_id):
                self._responses[delegation_id] = (response_id, {})
        elif active is not None:
            await self._collect_or_finish(delegation_id, active, response_event)

    async def _collect_or_finish(
        self, delegation_id: str, active: tuple[str, dict[str, dict[str, Any]]], event: dict[str, Any]
    ) -> None:
        """Collect unique calls and discard failed or stale responses."""
        response_id, calls = active
        event_type = event.get("type")
        if event_type == "response.output_item.done":
            item = event.get("item", {})
            call_id = item.get("call_id")
            if item.get("type") == "function_call" and isinstance(call_id, str):
                calls[call_id] = item
        elif event_type in {"response.completed", "response.failed", "response.incomplete"}:
            if event.get("response", {}).get("id") == response_id:
                self._responses.pop(delegation_id)
                if event_type == "response.completed" and calls:
                    await self._return_outputs(calls)

    async def _return_outputs(self, calls: dict[str, dict[str, Any]]) -> None:
        """Send function results before asking the active Responses backend to continue."""
        for call_id, item in calls.items():
            name = item.get("name", "")
            arguments = item.get("arguments")
            if not isinstance(name, str) or not isinstance(arguments, str):
                result = {"error": "The tool call is missing a name or arguments."}
            elif name == ASK_NEURO_SAN:
                result = await self._neuro_san.ask(arguments)
            else:
                # ZoneInfo may read the time-zone files from disk on its first lookup.
                result = await asyncio.to_thread(DemoTools.execute, name, arguments)
            await self._websocket.send_json(
                {
                    "type": "response.item.create",
                    "item": {"type": "function_call_output", "call_id": call_id, "output": json.dumps(result)},
                }
            )
            if name == ASK_NEURO_SAN:
                self._network_results[call_id] = result.get("network") if result.get("answer") else None
            LOGGER.info("GPT-Live tool %s returned %s", name, "an error" if "error" in result else "a result")
        await self._websocket.send_json({"type": "response.create"})
