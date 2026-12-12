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
from typing import Any
from typing import Awaitable
from typing import Callable

from apps.task_verification.agent_chat import AgentChat


class ModelPicker:
    """
    The demo's model picker: the same intent network on another model. Split from VerifierApp.

    Each choice is its own network, because neuro-san sets the model per network: pto_intent_network_haiku.hocon
    includes pto_intent_network.hocon and changes only its llm_config, so the prompts, tools and middleware are the
    same. Picking a model switches the network the app talks to and starts a new conversation; the sign-in, the
    record and the database are kept. The state lives in VerifierApp's latest["model"], so every page shows it.
    """

    LATEST_KEY: str = "model"
    CHOICES: list[dict[str, str]] = [
        {"network": "pto_intent_network", "label": "GPT-5.2"},
        {"network": "pto_intent_network_haiku", "label": "Claude Haiku 4.5"},
    ]

    def __init__(
        self,
        chat: AgentChat,
        latest: dict[str, dict[str, Any]],
        broadcast: Callable[[str, dict[str, Any]], Awaitable[None]],
        busy: Callable[[], bool],
    ) -> None:
        """
        :param chat: The conversation with the agent server; switching models starts a new one.
        :param latest: VerifierApp's latest events, resent to each page that opens; the picker's state goes there.
        :param broadcast: Sends an event to every open page.
        :param busy: Whether a turn is in flight; the model is not switched in the middle of one.
        """
        self.chat: AgentChat = chat
        self.latest: dict[str, dict[str, Any]] = latest
        self.broadcast: Callable[[str, dict[str, Any]], Awaitable[None]] = broadcast
        self.busy: Callable[[], bool] = busy

    def handlers(self) -> dict[str, Callable[[dict[str, Any]], Awaitable[None]]]:
        """:return: The page events the picker answers, by name."""
        return {"set_model": self.on_set_model}

    async def on_set_model(self, data: dict[str, Any]) -> None:
        """Switch to another model's network, if it is one of the choices and no turn is in flight."""
        network: str = str(data.get("network", ""))
        if network not in self.networks() or self.chat.agent_name not in self.networks():
            await self.broadcast("notice", {"error": f"No model choice {network!r} for this network."})
            return
        if self.busy():
            await self.broadcast("notice", {"error": "Agent still answering."})
            return
        await asyncio.to_thread(self.chat.switch, network)
        self.latest[self.LATEST_KEY] = self.state(network)
        await self.broadcast(self.LATEST_KEY, self.latest.get(self.LATEST_KEY))

    @classmethod
    def networks(cls) -> list[str]:
        """:return: The network of every choice."""
        return [choice.get("network") for choice in cls.CHOICES]

    @classmethod
    def state(cls, network: str) -> dict[str, Any]:
        """:return: The network in use, and the choices (none for a network without a model choice)."""
        return {"network": network, "choices": cls.CHOICES if network in cls.networks() else []}
