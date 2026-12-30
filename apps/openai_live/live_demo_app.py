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
import logging
import os
import re
import tomllib
from collections.abc import AsyncIterator
from http import HTTPStatus
from pathlib import Path
from urllib.parse import quote

from aiohttp import ClientError
from aiohttp import ClientSession
from aiohttp import ClientTimeout
from aiohttp import web

from apps.openai_live.demo_tools import ASK_NEURO_SAN
from apps.openai_live.demo_tools import DemoTools
from apps.openai_live.live_tool_session import LiveToolSession
from apps.openai_live.neuro_san_client import NeuroSanClient
from apps.openai_live.neuro_san_network import NeuroSanNetwork

LOGGER = logging.getLogger(__name__)
HOST = "127.0.0.1"
PORT = 8765
ORIGIN = f"http://{HOST}:{PORT}"
LIVE_SESSIONS_URL = "https://api.openai.com/v1/live/sessions"
LIVE_SIDEBAND_URL = "wss://api.openai.com/v1/live/sessions"
OPENAI_CLIENT = web.AppKey("openai_client", ClientSession)
NETWORK_CATALOG = Path(__file__).with_name("network_catalog.toml")


class LiveDemoApp:
    """Serve the demo and negotiate its WebRTC session with OpenAI."""

    def __init__(self, api_key: str) -> None:
        """Keep the project API key on the local server."""
        self._api_key = api_key
        self._sidebands: dict[str, tuple[asyncio.Task[None], LiveToolSession]] = {}

    def create_app(self) -> web.Application:
        """Register the demo page and its same-origin session endpoints."""
        app = web.Application(client_max_size=64 * 1024)
        app.cleanup_ctx.append(self._client_lifetime)
        app.router.add_get("/", self._index)
        app.router.add_post("/api/session", self._create_session)
        app.router.add_get("/api/session/{session_id}/network-results", self._network_results)
        return app

    async def _client_lifetime(self, app: web.Application) -> AsyncIterator[None]:
        """Keep the upstream connection pool alive until the server shuts down."""
        async with ClientSession(timeout=ClientTimeout(total=15)) as client:
            app[OPENAI_CLIENT] = client
            try:
                yield
            finally:
                workers = tuple(worker for worker, _ in self._sidebands.values())
                for worker in workers:
                    worker.cancel()
                await asyncio.gather(*workers, return_exceptions=True)

    @staticmethod
    async def _index(_request: web.Request) -> web.FileResponse:
        """Serve the page from the app directory even when launched from the repo root."""
        return web.FileResponse(Path(__file__).with_name("index.html"))

    async def _network_results(self, request: web.Request) -> web.Response:
        """Expose only the current conversation's Neuro-SAN completion statuses."""
        sideband = self._sidebands.get(request.match_info.get("session_id", ""))
        if sideband is None:
            raise web.HTTPNotFound()
        _, tool_session = sideband
        return web.json_response(tool_session.network_results(), headers={"Cache-Control": "no-store"})

    @staticmethod
    def _load_networks() -> tuple[NeuroSanNetwork, ...]:
        """Read and validate a fresh snapshot of the voice demo catalog."""
        entries = tomllib.loads(NETWORK_CATALOG.read_text(encoding="utf-8")).get("networks")
        if not isinstance(entries, list):
            raise ValueError("The catalog must contain [[networks]] entries or networks = [].")
        networks: list[NeuroSanNetwork] = []
        names: set[str] = set()
        fields = ("name", "label", "request_type", "example")
        for index, entry in enumerate(entries, start=1):
            if not isinstance(entry, dict) or set(entry) != set(fields):
                raise ValueError(f"Catalog entry {index} must define {', '.join(fields)}.")
            values = tuple(entry.get(field) for field in fields)
            if not all(isinstance(value, str) and value.strip() for value in values):
                raise ValueError(f"Catalog entry {index} must use nonempty strings for {', '.join(fields)}.")
            name, label, request_type, example = values
            if not re.fullmatch(r"[\w./-]+", name) or {"", ".", ".."}.intersection(name.split("/")):
                raise ValueError(f"Catalog entry {index} must use a relative Neuro-SAN network name: {name!r}.")
            if name in names:
                raise ValueError(f"Duplicate Neuro-SAN network name in catalog: {name!r}.")
            names.add(name)
            networks.append(NeuroSanNetwork(name, label, request_type, example))
        return tuple(networks)

    @staticmethod
    def _session_config(networks: tuple[NeuroSanNetwork, ...]) -> dict[str, object]:
        """Build both routing prompts and the tool schema from the same snapshot."""
        voice_network_instructions = ""
        backend_network_instructions = ""
        if networks:
            voice_routes = "\n".join(
                f"Delegate {network.request_type} to the Neuro-SAN {network.label} backend, "
                "even when you already know the answer. "
                f"For example, delegate {network.example!r} before answering."
                for network in networks
            )
            backend_routes = "\n".join(
                f"For {network.request_type}, call {ASK_NEURO_SAN} with {network.name} before answering, "
                "even if you know the answer."
                for network in networks
            )
            voice_network_instructions = (
                f"Delegation policy:\n{voice_routes}\nDelegate requests explicitly directed to Neuro-SAN. "
            )
            backend_network_instructions = (
                f"{backend_routes}\n"
                "Honor an explicit choice of an allowed network. If the caller requests Neuro-SAN and the "
                "network is unclear, ask which of the supported networks they want. "
                "When ask_neuro_san returns an answer, relay it faithfully. "
            )
        return {
            "model": "gpt-live-1.1",
            "instructions": (
                "You are the Neuro-SAN Studio voice demo. Reply briefly and listen when the user interrupts. "
                f"{voice_network_instructions}"
                "Delegate requests about current time or demo order status. "
                "Wait for the backend's result before answering. Handle ordinary greetings yourself."
            ),
            "delegation": {
                "type": "responses",
                "responses": {
                    "model": "gpt-6-luna",
                    "instructions": (
                        "For the current local time, use get_current_time with the corresponding IANA time zone. "
                        "Ask which city or time zone if none is clear from context. "
                        "For demo order status, use get_demo_order_status with the caller's order ID. "
                        "Ask for the ID if it is missing. Say when an order isn't found.\n"
                        f"{backend_network_instructions}"
                        "Report any tool error plainly. Keep answers short and base them on the tool results. "
                        "Do not call tools for casual conversation."
                    ),
                    "tools": DemoTools.definitions(networks),
                    "tool_choice": "auto",
                    "parallel_tool_calls": False,
                },
            },
        }

    async def _create_session(self, request: web.Request) -> web.Response:
        """Exchange a validated browser offer for an SDP answer."""
        if request.headers.get("Origin") != ORIGIN:
            return web.json_response({"error": "Unexpected request origin."}, status=HTTPStatus.FORBIDDEN)
        try:
            offer = await request.json()
        except ValueError:
            offer = None
        sdp = offer.get("sdp") if isinstance(offer, dict) else None
        if not isinstance(sdp, str) or not sdp.strip():
            return web.json_response({"error": "An SDP offer is required."}, status=HTTPStatus.BAD_REQUEST)
        if not self._api_key:
            return web.json_response(
                {"error": "Set OPENAI_API_KEY on the server."}, status=HTTPStatus.SERVICE_UNAVAILABLE
            )

        client = request.app.get(OPENAI_CLIENT)
        if client is None:
            raise web.HTTPServiceUnavailable(reason="The OpenAI HTTP client is unavailable.")
        return await self._start_session(client, sdp)

    async def _start_session(self, client: ClientSession, sdp: str) -> web.Response:
        """Load the catalog and use it throughout the OpenAI session handshake."""
        try:
            networks = await asyncio.to_thread(self._load_networks)
        except (OSError, ValueError):
            LOGGER.exception("Could not load the Neuro-SAN network catalog at %s", NETWORK_CATALOG)
            return web.json_response(
                {"error": "Could not read the Neuro-SAN catalog. Check the demo server log and try again."},
                status=HTTPStatus.SERVICE_UNAVAILABLE,
            )
        try:
            headers = {"Authorization": f"Bearer {self._api_key}"}
            async with client.post(
                LIVE_SESSIONS_URL,
                json={"session": self._session_config(networks), "transport": {"type": "webrtc", "sdp": sdp}},
                headers=headers,
                allow_redirects=False,
            ) as response:
                if response.status != HTTPStatus.CREATED:
                    LOGGER.warning(
                        "OpenAI Live session request failed with HTTP %s (request ID %s)",
                        response.status,
                        response.headers.get("x-request-id", "unavailable"),
                    )
                    return web.json_response(
                        {"error": f"OpenAI could not start a Live session (HTTP {response.status})."},
                        status=HTTPStatus.BAD_GATEWAY,
                    )
                result = await response.json()
            session = result.get("session") if isinstance(result, dict) else None
            transport = result.get("transport") if isinstance(result, dict) else None
            session_id = session.get("id") if isinstance(session, dict) else None
            answer = transport.get("sdp") if isinstance(transport, dict) else None
            if not isinstance(session_id, str) or not session_id or not isinstance(answer, str) or not answer:
                raise ValueError("The OpenAI response did not contain a session ID and SDP answer.")
            await self._open_sideband(client, session_id, headers, networks)
        except (ClientError, TimeoutError, ValueError):
            LOGGER.exception("Failed to create an OpenAI Live session")
            return web.json_response({"error": "Could not create a Live session."}, status=HTTPStatus.BAD_GATEWAY)

        return web.json_response(
            {"session": {"id": session_id}, "transport": {"sdp": answer}},
            status=HTTPStatus.CREATED,
            headers={"Cache-Control": "no-store"},
        )

    async def _open_sideband(
        self, client: ClientSession, session_id: str, headers: dict[str, str], networks: tuple[NeuroSanNetwork, ...]
    ) -> None:
        """Attach the server tool listener before the browser can ask for a lookup."""
        url = f"{LIVE_SIDEBAND_URL}/{quote(session_id, safe='')}/attach"
        async with asyncio.timeout(8):
            websocket = await client.ws_connect(url, headers=headers, heartbeat=20)
        allowed_networks = tuple(network.name for network in networks)
        tool_session = LiveToolSession(websocket, NeuroSanClient(client, allowed_networks))
        worker = asyncio.create_task(tool_session.run())
        self._sidebands[session_id] = (worker, tool_session)
        # Once the sideband closes, the page keeps its displayed results and the server can release them.
        worker.add_done_callback(lambda _worker: self._sidebands.pop(session_id, None))

    @staticmethod
    def main() -> None:
        """Run the demo on loopback."""
        logging.basicConfig(level=logging.INFO)
        LOGGER.info("Open the voice demo at %s", ORIGIN)
        app = LiveDemoApp(os.environ.get("OPENAI_API_KEY", "").strip()).create_app()
        web.run_app(app, host=HOST, port=PORT, print=None)


if __name__ == "__main__":
    LiveDemoApp.main()
