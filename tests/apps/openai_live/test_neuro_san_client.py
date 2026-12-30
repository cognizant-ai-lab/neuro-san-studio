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
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock

from aiohttp import ClientResponse
from aiohttp import ClientSession

from apps.openai_live.neuro_san_client import NEURO_SAN_TIMEOUT
from apps.openai_live.neuro_san_client import NEURO_SAN_URL
from apps.openai_live.neuro_san_client import NeuroSanClient


class TestNeuroSanClient(IsolatedAsyncioTestCase):
    """Test the approved network calls without starting a server."""

    @staticmethod
    def _client_with_stream(lines: list[bytes]) -> MagicMock:
        """Mock a successful HTTP response that streams the given JSON lines."""
        client = MagicMock(spec=ClientSession)
        response = MagicMock(spec=ClientResponse)
        response.content = MagicMock()
        response.content.__aiter__.return_value = iter(lines)
        client.post.return_value.__aenter__.return_value = response
        return client

    async def test_hello_world_returns_only_the_final_answer(self) -> None:
        """Read the final framework message and leave intermediate messages out."""
        client = self._client_with_stream(
            [
                b'{"response":{"type":"HUMAN","text":"Write a greeting."}}\n',
                b'{"response":{"type":"AI","text":"Drafting a greeting."}}\n',
                b'{"response":{"type":"AGENT_FRAMEWORK","text":"Hello, world!"}}\n',
            ]
        )
        with self.assertLogs("apps.openai_live.neuro_san_client", level="INFO") as captured:
            adapter = NeuroSanClient(client, ("basic/hello_world",))
            result = await adapter.ask('{"network":"basic/hello_world","query":" Write a greeting. "}')
        self.assertEqual(result, {"network": "basic/hello_world", "answer": "Hello, world!"})
        self.assertIn("Neuro-SAN completed basic/hello_world", captured.output[0])
        client.post.assert_called_once_with(
            f"{NEURO_SAN_URL}/basic/hello_world/streaming_chat",
            json={"user_message": {"text": "Write a greeting."}, "chat_filter": {"chat_filter_type": "MINIMAL"}},
            timeout=NEURO_SAN_TIMEOUT,
            allow_redirects=False,
        )

    async def test_music_nerd_is_allowed(self) -> None:
        """Route music queries to the other explicitly allowed network."""
        client = self._client_with_stream([b'{"response":{"type":"AGENT_FRAMEWORK","text":"The Beatles"}}\n'])
        result = await NeuroSanClient(client, ("basic/music_nerd",)).ask(
            '{"network":"basic/music_nerd","query":"Who recorded Yellow Submarine?"}'
        )
        self.assertEqual(result, {"network": "basic/music_nerd", "answer": "The Beatles"})
        self.assertEqual(client.post.call_args.args[0], f"{NEURO_SAN_URL}/basic/music_nerd/streaming_chat")

    async def test_rejects_invalid_arguments_before_http(self) -> None:
        """Reject unlisted networks and malformed requests without contacting Neuro-SAN."""
        client = MagicMock(spec=ClientSession)
        adapter = NeuroSanClient(client, ("basic/hello_world",))
        for arguments in (
            "{",
            '{"network":"https://example.invalid/network","query":"Find coffee."}',
            '{"network":"basic/../hello_world","query":"Write a greeting."}',
            '{"network":"basic/hello_world","query":" "}',
            '{"network":"basic/hello_world","query":"Hello","extra":true}',
        ):
            with self.subTest(arguments=arguments):
                self.assertIn("error", await adapter.ask(arguments))
        client.post.assert_not_called()

    async def test_missing_final_answer_returns_error(self) -> None:
        """Return a tool error when the stream closes before a final answer."""
        client = self._client_with_stream([b'{"response":{"type":"AI","text":"Intermediate output"}}\n'])
        with self.assertLogs("apps.openai_live.neuro_san_client", level="ERROR"):
            adapter = NeuroSanClient(client, ("basic/hello_world",))
            result = await adapter.ask(json.dumps({"network": "basic/hello_world", "query": "Hello"}))
        self.assertIn("error", result)

    async def test_setup_error_is_not_an_answer(self) -> None:
        """Treat a final setup error with no chat context as a tool failure."""
        client = self._client_with_stream(
            [b'{"response":{"type":"AGENT_FRAMEWORK","text":"No provider configured","chat_context":{}}}\n']
        )
        adapter = NeuroSanClient(client, ("basic/hello_world",))
        with self.assertLogs("apps.openai_live.neuro_san_client", level="ERROR"):
            result = await adapter.ask('{"network":"basic/hello_world","query":"Hello"}')
        self.assertIn("error", result)
