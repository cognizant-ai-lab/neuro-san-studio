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
from asyncio import Event
from http import HTTPStatus
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import ANY
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

from aiohttp import ClientResponse
from aiohttp import ClientSession
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from apps.openai_live.demo_tools import ASK_NEURO_SAN
from apps.openai_live.live_demo_app import LIVE_SESSIONS_URL
from apps.openai_live.live_demo_app import LIVE_SIDEBAND_URL
from apps.openai_live.live_demo_app import OPENAI_CLIENT
from apps.openai_live.live_demo_app import ORIGIN
from apps.openai_live.live_demo_app import LiveDemoApp

MUSIC_ENTRY = """[[networks]]
name = "basic/music_nerd"
label = "Music Nerd"
request_type = "questions about songs"
example = "Who recorded Yellow Submarine?"
"""
COFFEE_ENTRY = """[[networks]]
name = "basic/coffee_finder"
label = "Coffee Finder"
request_type = "requests for coffee at a given time"
example = "Where can I get coffee at 2 a.m.?"
"""


class TestLiveDemoApp(IsolatedAsyncioTestCase):
    """Verify the browser handshake route without making an OpenAI request."""

    @staticmethod
    async def _post_offer(app: web.Application, body: object, origin: str = ORIGIN) -> web.Response:
        """Dispatch a mocked request through the application's router."""
        request = make_mocked_request("POST", "/api/session", headers={"Origin": origin}, app=app)
        request.json = AsyncMock(return_value=body)
        route = await app.router.resolve(request)
        return await route.handler(request)

    @staticmethod
    def _app_with_upstream() -> tuple[web.Application, MagicMock]:
        """Share a mock OpenAI connection across requests to one running app."""
        app = LiveDemoApp("test-key").create_app()
        client = MagicMock(spec=ClientSession)
        client.ws_connect = AsyncMock()
        upstream = MagicMock(spec=ClientResponse)
        client.post.return_value.__aenter__.return_value = upstream
        upstream.status = HTTPStatus.CREATED
        upstream.content = MagicMock()
        upstream.json = AsyncMock(
            return_value={"session": {"id": "live_123", "model": "gpt-live-1.1"}, "transport": {"sdp": "answer"}}
        )
        app[OPENAI_CLIENT] = client
        return app, client

    @staticmethod
    def _network_schema(session: dict[str, Any]) -> dict[str, Any]:
        """Read the network parameter sent to the Responses backend."""
        backend = session.get("delegation", {}).get("responses", {})
        ask = next(tool for tool in backend.get("tools", []) if tool.get("name") == ASK_NEURO_SAN)
        return ask.get("parameters", {}).get("properties", {}).get("network", {})

    async def test_rejects_other_origins(self) -> None:
        """Do not start a Live session from another browser origin."""
        app = LiveDemoApp("test-key").create_app()
        response = await self._post_offer(app, {"sdp": "offer"}, origin="https://example.com")
        self.assertEqual(response.status, HTTPStatus.FORBIDDEN)

    async def test_rejects_missing_or_invalid_sdp(self) -> None:
        """Require a nonempty SDP string."""
        app = LiveDemoApp("test-key").create_app()
        for payload in (None, [], {}, {"sdp": ""}, {"sdp": 7}):
            with self.subTest(payload=payload):
                response = await self._post_offer(app, payload)
                self.assertEqual(response.status, HTTPStatus.BAD_REQUEST)

    async def test_reports_missing_api_key(self) -> None:
        """Explain how to configure credentials when the server key is missing."""
        response = await self._post_offer(LiveDemoApp("").create_app(), {"sdp": "offer"})
        self.assertEqual(response.status, HTTPStatus.SERVICE_UNAVAILABLE)

    @patch("apps.openai_live.live_demo_app.LiveToolSession")
    async def test_returns_session_and_answer(self, tool_session: MagicMock) -> None:
        """Attach the tool listener before returning the SDP answer."""
        app, client = self._app_with_upstream()
        tool_session.return_value.run = AsyncMock()

        response = await self._post_offer(app, {"sdp": "offer"})

        client.post.assert_called_once_with(
            LIVE_SESSIONS_URL,
            json={"session": ANY, "transport": {"type": "webrtc", "sdp": "offer"}},
            headers={"Authorization": "Bearer test-key"},
            allow_redirects=False,
        )
        client.ws_connect.assert_awaited_once_with(
            f"{LIVE_SIDEBAND_URL}/live_123/attach", headers={"Authorization": "Bearer test-key"}, heartbeat=20
        )
        tool_session.assert_called_once_with(client.ws_connect.return_value, ANY)
        self.assertEqual(response.status, HTTPStatus.CREATED)
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        self.assertEqual(json.loads(response.body), {"session": {"id": "live_123"}, "transport": {"sdp": "answer"}})

    @patch("apps.openai_live.live_demo_app.LiveToolSession")
    async def test_network_results_belong_to_the_active_session(self, tool_session: MagicMock) -> None:
        """Return the session's outcomes and refuse an unknown session ID."""
        app, _ = self._app_with_upstream()
        closed = Event()
        tool_session.return_value.run = AsyncMock(side_effect=closed.wait)
        results = {"answered-call": "basic/coffee_finder", "failed-call": None}
        tool_session.return_value.network_results.return_value = results
        await self._post_offer(app, {"sdp": "offer"})
        try:
            response = await self._get_network_results(app, "live_123")
            self.assertEqual(response.status, HTTPStatus.OK)
            self.assertEqual(response.headers.get("Cache-Control"), "no-store")
            self.assertEqual(json.loads(response.body), results)
            with self.assertRaises(web.HTTPNotFound):
                await self._get_network_results(app, "live_unknown")
        finally:
            closed.set()

    @staticmethod
    async def _get_network_results(app: web.Application, session_id: str) -> web.Response:
        """Dispatch a browser status request through the application's router."""
        path = f"/api/session/{session_id}/network-results"
        request = make_mocked_request("GET", path, app=app, match_info={"session_id": session_id})
        route = await app.router.resolve(request)
        return await route.handler(request)

    @patch("apps.openai_live.live_demo_app.LiveToolSession")
    async def test_new_conversations_use_catalog_edits(self, tool_session: MagicMock) -> None:
        """Keep the prompts, tool schema, and allowlist on each conversation's own snapshot."""
        app, client = self._app_with_upstream()
        tool_session.return_value.run = AsyncMock()
        with TemporaryDirectory() as directory:
            catalog = Path(directory) / "network_catalog.toml"
            with patch("apps.openai_live.live_demo_app.NETWORK_CATALOG", catalog):
                catalog.write_text(MUSIC_ENTRY, encoding="utf-8")
                response = await self._post_offer(app, {"sdp": "first offer"})
                self.assertEqual(response.status, HTTPStatus.CREATED)
                catalog.write_text(
                    COFFEE_ENTRY + MUSIC_ENTRY.replace("Music Nerd", "Updated Music Nerd"), encoding="utf-8"
                )
                response = await self._post_offer(app, {"sdp": "second offer"})
                self.assertEqual(response.status, HTTPStatus.CREATED)

        first, second = (call.kwargs.get("json", {}).get("session", {}) for call in client.post.call_args_list)
        self.assertIn("the Neuro-SAN Music Nerd backend", first.get("instructions"))
        self.assertNotIn("Coffee Finder", first.get("instructions"))
        self.assertEqual(self._network_schema(first).get("enum"), ["basic/music_nerd"])
        self.assertIn("the Neuro-SAN Updated Music Nerd backend", second.get("instructions"))
        self.assertIn("Where can I get coffee at 2 a.m.?", second.get("instructions"))
        backend = second.get("delegation", {}).get("responses", {})
        self.assertIn(f"call {ASK_NEURO_SAN} with basic/coffee_finder", backend.get("instructions", ""))
        target = self._network_schema(second)
        self.assertEqual(target.get("enum"), ["basic/coffee_finder", "basic/music_nerd"])
        self.assertIn("basic/music_nerd (Updated Music Nerd)", target.get("description", ""))

        old_adapter, new_adapter = (call.args[1] for call in tool_session.call_args_list)
        arguments = '{"network":"basic/coffee_finder","query":"Where can I get coffee?"}'
        self.assertIn("error", await old_adapter.ask(arguments))
        self.assertEqual(client.post.call_count, 2)
        stream = client.post.return_value.__aenter__.return_value.content
        stream.__aiter__.return_value = [b'{"response":{"type":"AGENT_FRAMEWORK","text":"Cafe"}}\n']
        self.assertEqual(await new_adapter.ask(arguments), {"network": "basic/coffee_finder", "answer": "Cafe"})

    @patch("apps.openai_live.live_demo_app.LiveToolSession")
    async def test_conversation_recovers_after_fixing_a_catalog(self, tool_session: MagicMock) -> None:
        """Describe bad catalog saves and load a corrected file on the next attempt."""
        app, client = self._app_with_upstream()
        tool_session.return_value.run = AsyncMock()
        with TemporaryDirectory() as directory:
            catalog = Path(directory) / "network_catalog.toml"
            with patch("apps.openai_live.live_demo_app.NETWORK_CATALOG", catalog):
                for contents in (None, "[[networks]", MUSIC_ENTRY.replace("basic/music_nerd", "basic/../music_nerd")):
                    with self.subTest(contents=contents):
                        if contents is not None:
                            catalog.write_text(contents, encoding="utf-8")
                        with self.assertLogs("apps.openai_live.live_demo_app", level="ERROR"):
                            response = await self._post_offer(app, {"sdp": "offer"})
                        self.assertEqual(response.status, HTTPStatus.SERVICE_UNAVAILABLE)
                        self.assertIn("catalog", json.loads(response.body).get("error", ""))
                client.post.assert_not_called()
                catalog.write_text("networks = []", encoding="utf-8")
                response = await self._post_offer(app, {"sdp": "offer"})
                self.assertEqual(response.status, HTTPStatus.CREATED)

        session = client.post.call_args.kwargs.get("json", {}).get("session", {})
        tools = session.get("delegation", {}).get("responses", {}).get("tools", [])
        self.assertEqual([tool.get("name") for tool in tools], ["get_current_time", "get_demo_order_status"])
