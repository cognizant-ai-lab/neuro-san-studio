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
import sqlite3
from typing import Any
from typing import Awaitable
from typing import Callable

from apps.task_verification.agent_chat import AgentChat
from apps.task_verification.hr_database_view import HrDatabaseView
from task_verification.pto_provenance.coded_tools.schedule_pto import SchedulePto


class SignInControls:
    """
    The demo's sign-in: the employee types their ID, and the system books leave for them. Split from VerifierApp.

    Only for networks that take the employee from sly_data (NETWORKS): pto_network's middleware takes the employee
    from the agent, so sending one there would make the tool and the verifier disagree. The ID is checked against the
    HR database's employees table (read-only), then sent as sly_data on every turn (SchedulePto.SIGNED_IN_KEY), which
    the LLMs never see. A demo login, not authentication: there is no password.

    The state lives in VerifierApp's latest["sign_in"], so every page, including one opened later, shows the same
    employee. One presenter at a time.
    """

    NETWORKS: frozenset[str] = frozenset({"pto_intent_network", "pto_intent_network_haiku"})
    LATEST_KEY: str = "sign_in"

    def __init__(
        self,
        chat: AgentChat,
        latest: dict[str, dict[str, Any]],
        broadcast: Callable[[str, dict[str, Any]], Awaitable[None]],
    ) -> None:
        """
        :param chat: The conversation with the agent server; a new employee starts a new conversation.
        :param latest: VerifierApp's latest events, resent to each page that opens; the sign-in state goes there.
        :param broadcast: Sends an event to every open page.
        """
        self.chat: AgentChat = chat
        self.latest: dict[str, dict[str, Any]] = latest
        self.broadcast: Callable[[str, dict[str, Any]], Awaitable[None]] = broadcast

    def handlers(self) -> dict[str, Callable[[dict[str, Any]], Awaitable[None]]]:
        """:return: The page events these controls answer, by name."""
        return {"sign_in": self.on_sign_in, "sign_out": self.on_sign_out}

    async def on_sign_in(self, data: dict[str, Any]) -> None:
        """Sign an employee in, if the HR database knows the ID, and start a new conversation for them."""
        employee_id: str = str(data.get("employee_id", "")).strip().upper()
        employees: list[dict[str, Any]] = (await asyncio.to_thread(HrDatabaseView.read)).get("employees", [])
        employee: dict[str, Any] | None = next(
            (row for row in employees if row.get("employee_id") == employee_id), None
        )
        if employee is None:
            await self.broadcast("notice", {"error": f"No employee {employee_id!r} in the HR database."})
            return
        await asyncio.to_thread(self.chat.reset)
        await self.push(employee)

    async def on_sign_out(self, _data: dict[str, Any]) -> None:
        """Sign out and forget the conversation."""
        await asyncio.to_thread(self.chat.reset)
        await self.push(None)

    async def push(self, employee: dict[str, Any] | None) -> None:
        """Record who is signed in now, and tell every page."""
        self.latest[self.LATEST_KEY] = await asyncio.to_thread(self.state, self.chat.agent_name, employee)
        await self.broadcast(self.LATEST_KEY, self.latest.get(self.LATEST_KEY))

    @classmethod
    def state(cls, network: str, employee: dict[str, Any] | None) -> dict[str, Any]:
        """:return: Whether this network needs a sign-in, who is signed in, and the employees to pick from."""
        try:
            employees: list[dict[str, Any]] = HrDatabaseView.read().get("employees", [])
        except sqlite3.OperationalError:
            employees = []  # the database was being re-created; the list is only a hint on the sign-in screen
        return {"required": network in cls.NETWORKS, "employee": employee, "employees": employees}

    @classmethod
    def needs_sign_in(cls, latest: dict[str, dict[str, Any]], network: str) -> bool:
        """:return: Whether this network takes the employee from the sign-in and no one is signed in."""
        return network in cls.NETWORKS and latest.get(cls.LATEST_KEY, {}).get("employee") is None

    @classmethod
    def sly_data(
        cls, latest: dict[str, dict[str, Any]], network: str, extra: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        """:return: A turn's sly_data: the signed-in employee (sign-in networks only) and any extra keys, or None."""
        sly_data: dict[str, Any] = dict(extra or {})
        employee: dict[str, Any] | None = latest.get(cls.LATEST_KEY, {}).get("employee")
        if employee is not None and network in cls.NETWORKS:
            sly_data[SchedulePto.SIGNED_IN_KEY] = employee.get("employee_id")
        return sly_data or None
