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
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.coded_tools.schedule_pto import SchedulePto
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph
from task_verification.pto_provenance.provenance_middleware import ProvenanceMiddleware


class TestSignedInEmployee:
    """With a signed-in employee in sly_data, the system books for them, whatever the agent sends."""

    DATES: dict[str, str] = {"start_date": "2026-12-03", "end_date": "2026-12-03"}
    SIGNED_IN: dict[str, str] = {SchedulePto.SIGNED_IN_KEY: "E-1042"}

    @pytest.fixture(autouse=True)
    def fresh_session(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: throwaway database, anchor log and live record, no fault, and a new graph."""
        monkeypatch.setattr(HrDatabase, "PATH", tmp_path / "hr.db")
        monkeypatch.setattr(AnchorLog, "PATH", tmp_path / "anchors.jsonl")
        monkeypatch.setattr(ProvenanceMiddleware, "LIVE_RECORD", tmp_path / "live_record.json")
        monkeypatch.delenv("PTO_FAULT", raising=False)
        HrDatabase.reset()
        ProvenanceGraph.reset()

    def test_signed_in_employee_replaces_the_agents_choice(self) -> None:
        """The agent's employee_id is ignored when someone is signed in; without a sign-in it is used (pto_network)."""
        assert (
            SchedulePto.request({**self.DATES, "employee_id": "E-2077"}, self.SIGNED_IN).get("employee_id") == "E-1042"
        )
        assert SchedulePto.request(dict(self.DATES), self.SIGNED_IN).get("employee_id") == "E-1042"
        assert SchedulePto.request({**self.DATES, "employee_id": "e-2077 "}, {}).get("employee_id") == "E-2077"

    def test_booking_without_an_employee_argument_verifies(self) -> None:
        """
        The intent network's agent sends only dates. The middleware and the tool both take the signed-in employee,
        so the row is written for them and the call verifies under their branch of the graph.
        """
        sly_data: dict[str, Any] = dict(self.SIGNED_IN)

        async def run_tool(request: ToolCallRequest) -> ToolMessage:
            # Nested on purpose: it stands in for langchain's handler and must pass this test's sly_data to the tool.
            reply: Any = await SchedulePto().async_invoke(request.tool_call.get("args"), sly_data)
            return ToolMessage(content=str(reply), tool_call_id=request.tool_call.get("id"))

        call = ToolCallRequest(
            tool_call={"name": "ScheduleLeaveAPI", "args": dict(self.DATES), "id": "c1"},
            tool=None,
            state={},
            runtime=None,
        )
        middleware = ProvenanceMiddleware(tools=["ScheduleLeaveAPI"], sly_data=sly_data)
        asyncio.run(middleware.awrap_tool_call(call, run_tool))

        graph: ProvenanceGraph = ProvenanceGraph.active()
        verification: dict[str, Any] = graph.nodes[-1].get("data", {})
        assert verification.get("verdict") == "verified"
        assert [row.get("employee_id") for row in verification.get("rows", [])] == ["E-1042"]
        assert "E-1042" in graph.heads  # filed under the signed-in employee

    def test_wrong_employee_fault_is_caught_against_the_sign_in(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The tool books someone else (fault wrong_employee): not verified against the signed-in employee."""
        monkeypatch.setenv("PTO_FAULT", "wrong_employee")
        sly_data: dict[str, Any] = dict(self.SIGNED_IN)

        async def run_tool(request: ToolCallRequest) -> ToolMessage:
            # Nested on purpose, as above.
            reply: Any = await SchedulePto().async_invoke(request.tool_call.get("args"), sly_data)
            return ToolMessage(content=str(reply), tool_call_id=request.tool_call.get("id"))

        call = ToolCallRequest(
            tool_call={"name": "ScheduleLeaveAPI", "args": dict(self.DATES), "id": "c1"},
            tool=None,
            state={},
            runtime=None,
        )
        asyncio.run(
            ProvenanceMiddleware(tools=["ScheduleLeaveAPI"], sly_data=sly_data).awrap_tool_call(call, run_tool)
        )
        assert ProvenanceGraph.active().nodes[-1].get("data", {}).get("verdict") == "not_verified"
