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
import logging

from aiohttp import ClientError
from aiohttp import ClientSession
from aiohttp import ClientTimeout
from aiohttp import StreamReader

LOGGER = logging.getLogger(__name__)
NEURO_SAN_URL = "http://127.0.0.1:8080/api/v1"
NEURO_SAN_TIMEOUT = ClientTimeout(total=30, connect=3)


class NeuroSanClient:  # pylint: disable=too-few-public-methods
    """Ask an approved local Neuro-SAN network for a single answer."""

    def __init__(self, client: ClientSession, allowed_networks: tuple[str, ...]) -> None:
        """Use the shared HTTP pool and this conversation's network choices."""
        self._client = client
        self._allowed_networks = allowed_networks

    async def ask(self, arguments_json: str) -> dict[str, str]:
        """Validate a model-generated tool call and return only the answer text."""
        try:
            arguments = json.loads(arguments_json)
        except json.JSONDecodeError:
            return {"error": "The Neuro-SAN tool arguments were not valid JSON."}
        if not isinstance(arguments, dict) or set(arguments) != {"network", "query"}:
            return {"error": "Provide a Neuro-SAN network and a query."}
        network = arguments.get("network")
        query = arguments.get("query")
        if not isinstance(network, str) or network not in self._allowed_networks:
            return {"error": f"Choose a Neuro-SAN network from {', '.join(self._allowed_networks)}."}
        if not isinstance(query, str) or not query.strip() or len(query) > 2000:
            return {"error": "Provide a nonempty Neuro-SAN query of at most 2000 characters."}

        try:
            async with self._client.post(
                f"{NEURO_SAN_URL}/{network}/streaming_chat",
                json={"user_message": {"text": query.strip()}, "chat_filter": {"chat_filter_type": "MINIMAL"}},
                timeout=NEURO_SAN_TIMEOUT,
                allow_redirects=False,
            ) as response:
                response.raise_for_status()
                answer = await self._read_answer(response.content)
            if not answer:
                raise ValueError("Missing final AGENT_FRAMEWORK answer.")
        except (ClientError, TimeoutError, ValueError):
            LOGGER.exception("Neuro-SAN request failed for %s", network)
            return {"error": "The Neuro-SAN network did not return an answer. Check the local server."}
        LOGGER.info("Neuro-SAN completed %s", network)
        return {"network": network, "answer": answer}

    @staticmethod
    async def _read_answer(content: StreamReader) -> str:
        """Read Neuro-SAN's newline-delimited JSON and extract the last final answer."""
        answer = ""
        async for line in content:
            if not line.strip():
                continue
            frame = json.loads(line)
            response = frame.get("response") if isinstance(frame, dict) else None
            if isinstance(response, dict) and response.get("type") == "AGENT_FRAMEWORK":
                # Neuro-SAN sends setup errors as final messages with an empty chat context.
                if response.get("chat_context") == {}:
                    raise ValueError("Neuro-SAN returned a setup error before starting the network.")
                candidate = response.get("text")
                if isinstance(candidate, str) and candidate.strip():
                    answer = candidate.strip()
        return answer
