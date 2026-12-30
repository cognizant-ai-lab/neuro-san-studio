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

import json
from typing import Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock

from aiohttp import ClientWebSocketResponse

from apps.openai_live.live_tool_session import LiveToolSession
from apps.openai_live.neuro_san_client import NeuroSanClient


class TestLiveToolSession(IsolatedAsyncioTestCase):
    """Verify the GPT-Live tool event lifecycle without opening a WebSocket."""

    @staticmethod
    async def _send_event(session: LiveToolSession, delegation_id: str, **nested: Any) -> None:
        """Send a nested Responses event as GPT-Live forwards it."""
        await session.handle_event({"type": "response.event", "delegation_id": delegation_id, "event": nested})

    async def test_returns_multiple_outputs_once(self) -> None:
        """Two calls produce separate results and exactly one continuation."""
        websocket = MagicMock(spec=ClientWebSocketResponse)
        session = LiveToolSession(websocket, MagicMock(spec=NeuroSanClient))
        await self._send_event(session, "task-1", type="response.created", response={"id": "resp-1"})
        item = {"type": "function_call", "name": "get_demo_order_status", "arguments": '{"order_id":"DEMO-123"}'}
        for call_id in ("call-1", "call-1", "call-2"):
            await self._send_event(
                session, "task-1", type="response.output_item.done", item={**item, "call_id": call_id}
            )
        websocket.send_json.assert_not_awaited()
        for _ in range(2):
            await self._send_event(
                session, "task-1", type="response.completed", response={"id": "resp-1", "output": []}
            )

        events = [request.args[0] for request in websocket.send_json.await_args_list]
        self.assertEqual([event.get("type") for event in events], ["response.item.create"] * 2 + ["response.create"])
        items = [event.get("item") for event in events[:2]]
        self.assertEqual([item.get("call_id") for item in items], ["call-1", "call-2"])
        for output in items:
            self.assertEqual(json.loads(output.get("output", "{}")), {"order_id": "DEMO-123", "status": "shipped"})
        self.assertEqual(session.network_results(), {})

    async def test_does_not_continue_plain_or_failed_responses(self) -> None:
        """A conversational response or a failed tool response sends no tool output."""
        websocket = MagicMock(spec=ClientWebSocketResponse)
        session = LiveToolSession(websocket, MagicMock(spec=NeuroSanClient))
        await self._send_event(session, "task-1", type="response.created", response={"id": "resp-1"})
        await self._send_event(session, "task-1", type="response.completed", response={"id": "resp-1"})
        await self._send_event(session, "task-2", type="response.created", response={"id": "resp-2"})
        await self._send_event(
            session, "task-2", type="response.output_item.done", item={"type": "function_call", "call_id": "call-1"}
        )
        await self._send_event(session, "task-2", type="response.failed", response={"id": "resp-2"})
        websocket.send_json.assert_not_awaited()

    async def test_reports_completed_neuro_san_calls(self) -> None:
        """Expose the network or a failure only after the tool has completed."""
        for result, expected_network in (
            ({"network": "basic/hello_world", "answer": "Hello, world!"}, "basic/hello_world"),
            ({"error": "The Neuro-SAN network did not return an answer."}, None),
        ):
            with self.subTest(result=result):
                await self._check_neuro_san_result(result, expected_network)

    async def _check_neuro_san_result(self, result: dict[str, str], expected_network: str | None) -> None:
        """Drive a tool call and verify its result on both transports."""
        websocket = MagicMock(spec=ClientWebSocketResponse)
        neuro_san = MagicMock(spec=NeuroSanClient)
        neuro_san.ask.return_value = result
        session = LiveToolSession(websocket, neuro_san)
        arguments = '{"network":"basic/hello_world","query":"Write a two-word greeting."}'
        await self._send_event(session, "task", type="response.created", response={"id": "resp"})
        await self._send_event(
            session,
            "task",
            type="response.output_item.done",
            item={"type": "function_call", "name": "ask_neuro_san", "call_id": "call", "arguments": arguments},
        )
        neuro_san.ask.assert_not_awaited()
        self.assertEqual(session.network_results(), {})
        await self._send_event(session, "task", type="response.completed", response={"id": "resp"})
        neuro_san.ask.assert_awaited_once_with(arguments)
        self.assertEqual(session.network_results(), {"call": expected_network})
        output, resume = [request.args[0] for request in websocket.send_json.await_args_list]
        self.assertEqual(output.get("type"), "response.item.create")
        self.assertEqual(
            output.get("item"), {"type": "function_call_output", "call_id": "call", "output": json.dumps(result)}
        )
        self.assertEqual(resume, {"type": "response.create"})
