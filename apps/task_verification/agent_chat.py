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

import threading
from typing import Any
from typing import Callable

from neuro_san.client.agent_session_factory import AgentSessionFactory
from neuro_san.client.streaming_input_processor import StreamingInputProcessor
from neuro_san.interfaces.agent_session import AgentSession


class AgentChat:
    """
    The employee's side of one conversation with pto_network, on a running neuro-san server, over HTTP.

    The same path the studio UI takes: the demo never runs the agents itself, so the verdicts it shows still come
    only from the record the server's middleware saves. Every streamed message is handed to a callback as it
    arrives; its "origin" names the chain of agents that produced it, which drives the page's live agent graph.
    The conversation context is kept between turns, so the agent can ask a clarifying question and get an answer.
    Thread safety: a lock keeps one turn at a time.
    """

    AGENT_NAME: str = "pto_network"
    CONNECT_TIMEOUT_SECONDS: int = 5
    # Every message, not just the final answer: the live agent graph needs each agent's messages.
    CHAT_FILTER: dict[str, str] = {"chat_filter_type": "MAXIMAL"}

    def __init__(self, host: str, port: int, agent_name: str = AGENT_NAME) -> None:
        """
        :param host: The neuro-san server's host. :param port: Its HTTP port.
        :param agent_name: The network to chat with: pto_network, or pto_intent_network for intent monitoring.
        """
        self.host: str = host
        self.port: int = port
        self.agent_name: str = agent_name
        self.chat_context: dict[str, Any] = {}  # returned by the server; sent back to continue the conversation
        self.lock: threading.Lock = threading.Lock()

    def send(
        self, text: str, on_message: Callable[[dict[str, Any]], None], sly_data: dict[str, Any] | None = None
    ) -> tuple[str, dict[str, Any]]:
        """
        Send one employee message and wait for the network's final answer (this can take tens of seconds).

        :param on_message: Called with each streamed message (type, origin, text) as it arrives.
        :param sly_data: Private data for this turn only, never shown to the LLMs (the confirmed requests).
        :return: The answer the employee would see, and the sly_data the network returned (only the keys its Front
            Man's allow.to_upstream lets through, such as a proposal); empty if none.
        :raises ValueError: If the server cannot be reached or the request fails (neuro-san's HTTP session raises it).
        """
        with self.lock:
            session: AgentSession = self.session()
            input_processor: StreamingInputProcessor = StreamingInputProcessor(session=session)
            processor = input_processor.get_message_processor()
            request: dict[str, Any] = input_processor.formulate_chat_request(
                text, sly_data=sly_data, chat_context=self.chat_context, chat_filter=self.CHAT_FILTER
            )
            for chat_response in session.streaming_chat(request):
                message: dict[str, Any] = chat_response.get("response", {})
                processor.process_message(message)
                on_message(message)
            self.chat_context = processor.get_chat_context() or self.chat_context
            return processor.get_compiled_answer() or "", processor.get_sly_data() or {}

    def reset(self) -> None:
        """Forget the conversation, so the next message starts a new one."""
        with self.lock:
            self.chat_context = {}

    def switch(self, agent_name: str) -> None:
        """Talk to another network from the next message on, in a new conversation (ModelPicker)."""
        with self.lock:  # waits for a turn in flight, so it never changes network mid-turn
            self.agent_name = agent_name
            self.chat_context = {}

    def status(self) -> dict[str, Any]:
        """
        :return: status ("ready", "no_agent": server up but the network not served, or "offline") and agents, the
            network's graph as [{"name": agent, "tools": [down-chain agents]}] for the page to draw.
        """
        try:
            info: dict[str, Any] = self.session().connectivity({})
        except ValueError:
            return {"status": "offline", "agents": []}
        agents: list[dict[str, Any]] = [
            {"name": entry.get("origin"), "tools": entry.get("tools", [])}
            for entry in info.get("connectivity_info", [])
        ]
        return {"status": "ready" if agents else "no_agent", "agents": agents, "network": self.agent_name}

    def address(self) -> str:
        """:return: The agent server's host:port, for messages."""
        return f"{self.host}:{self.port}"

    def session(self) -> AgentSession:
        """:return: A fresh HTTP session to the network (cheap: it holds only the address)."""
        return AgentSessionFactory().create_session(
            "http",
            self.agent_name,
            hostname=self.host,
            port=self.port,
            connect_timeout_in_seconds=self.CONNECT_TIMEOUT_SECONDS,
        )
