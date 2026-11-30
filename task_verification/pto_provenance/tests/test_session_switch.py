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
import json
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
from task_verification.pto_provenance.session_switch import SessionSwitch


class TestSessionSwitch:
    """A demo starts a fresh record in a running server by changing the session file; nothing else does."""

    ARGS: dict[str, str] = {"employee_id": "E-1042", "start_date": "2026-12-03", "end_date": "2026-12-03"}

    @pytest.fixture(autouse=True)
    def fresh_server(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: throwaway files, and a server that has seen no graph and no session yet."""
        monkeypatch.setattr(HrDatabase, "PATH", tmp_path / "hr.db")
        monkeypatch.setattr(AnchorLog, "PATH", tmp_path / "anchors.jsonl")
        monkeypatch.setattr(ProvenanceMiddleware, "LIVE_RECORD", tmp_path / "live_record.json")
        monkeypatch.setattr(ProvenanceGraph, "_active", None)
        monkeypatch.setattr(ProvenanceMiddleware, "_in_use", None)
        monkeypatch.delenv("PTO_FAULT", raising=False)
        HrDatabase.reset()

    def book(self) -> ProvenanceGraph:
        """One watched call through the middleware, with the real tool. :return: The graph it went into."""
        tool_call: dict[str, Any] = {"name": "ScheduleLeaveAPI", "args": dict(self.ARGS), "id": "llm-call"}
        request = ToolCallRequest(tool_call=tool_call, tool=None, state={}, runtime=None)
        asyncio.run(ProvenanceMiddleware(tools=["ScheduleLeaveAPI"]).awrap_tool_call(request, self.run_tool))
        return ProvenanceGraph.active()

    @staticmethod
    async def run_tool(request: ToolCallRequest) -> ToolMessage:
        """Stands in for langchain's handler: runs the real tool and wraps its reply the way langchain does."""
        reply: Any = await SchedulePto().async_invoke(request.tool_call.get("args"), {})
        return ToolMessage(content=str(reply), tool_call_id=request.tool_call.get("id"))

    def test_file_holds_a_new_id_each_time(self) -> None:
        """No file: no session. Each start_new writes a different id, which current() reads back."""
        assert SessionSwitch.current() is None
        first: str = SessionSwitch.start_new()
        assert SessionSwitch.current() == first
        assert SessionSwitch.start_new() != first

    def test_same_session_keeps_one_record(self) -> None:
        """A new chat does not touch the file, so calls keep going into the same record."""
        SessionSwitch.start_new()
        first: ProvenanceGraph = self.book()
        second: ProvenanceGraph = self.book()
        assert second is first
        assert len([node for node in first.nodes if node.get("kind") == "verification"]) == 2

    def test_new_session_starts_a_fresh_record(self) -> None:
        """Reset Demo: the next call starts a new graph. The old run's anchors stay in the append-only log."""
        SessionSwitch.start_new()
        old: ProvenanceGraph = self.book()
        SessionSwitch.start_new()
        new: ProvenanceGraph = self.book()

        assert new.run_id != old.run_id
        assert len([node for node in new.nodes if node.get("kind") == "verification"]) == 1
        saved: dict[str, Any] = json.loads(ProvenanceMiddleware.LIVE_RECORD.read_text(encoding="utf-8"))
        assert saved.get("head") == new.head()
        assert AnchorLog.latest(old.run_id) == old.head()
        assert new.intact(anchor=AnchorLog.latest(new.run_id))

    def test_first_session_after_calls_without_one_starts_a_fresh_record(self) -> None:
        """
        Calls made before any demo wrote a session (say, from the studio UI), then the demo page starts and wipes the
        database: the change from no session to a session must also start a fresh record.
        """
        before: ProvenanceGraph = self.book()
        SessionSwitch.start_new()
        assert self.book().run_id != before.run_id

    def test_leftover_file_does_not_discard_a_runners_record(self) -> None:
        """
        pto_runner starts its own graph per session. A graph someone else started is adopted as it is, so a session
        file left by an earlier demo cannot throw it away, even after the middleware used an older graph.
        """
        SessionSwitch.start_new()
        self.book()  # the middleware has used a graph under this session
        SessionSwitch.start_new()  # left over from a later demo
        runners: ProvenanceGraph = ProvenanceGraph.reset()
        assert self.book() is runners
        assert self.book() is runners  # and it stays in use
