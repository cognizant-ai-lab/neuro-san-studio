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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.coded_tools.schedule_pto import SchedulePto
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.idempotency_context import IdempotencyContext
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph
from task_verification.pto_provenance.provenance_middleware import ProvenanceMiddleware


class TestProvenanceMiddleware:
    """The middleware end to end, without an LLM: one tool call goes in, the graph and the anchor log come out."""

    ARGS: dict[str, str] = {"employee_id": "E-1042", "start_date": "2026-12-03", "end_date": "2026-12-03"}

    @pytest.fixture(autouse=True)
    def fresh_session(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: throwaway database and anchor log, no fault, and a new graph (a new chat session)."""
        monkeypatch.setattr(HrDatabase, "PATH", tmp_path / "hr.db")
        monkeypatch.setattr(AnchorLog, "PATH", tmp_path / "anchors.jsonl")
        monkeypatch.setattr(ProvenanceMiddleware, "LIVE_RECORD", tmp_path / "live_record.json")
        monkeypatch.delenv("PTO_FAULT", raising=False)
        HrDatabase.reset()
        ProvenanceGraph.reset()

    @staticmethod
    async def run_tool(request: ToolCallRequest) -> ToolMessage:
        """Stands in for langchain's handler: runs the real tool and wraps its reply the way langchain does."""
        reply: Any = await SchedulePto().async_invoke(request.tool_call.get("args"), {})
        return ToolMessage(content=str(reply), tool_call_id=request.tool_call.get("id"))

    def test_lying_tool_is_recorded_as_not_verified(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """
        The tool writes nothing but tells the agent "submitted" (fault no_write). The agent must get that reply
        unchanged; the graph must hold the call, the reply and a not_verified verdict under one key; and the anchor
        log must hold the graph's newest hash.
        """
        monkeypatch.setenv("PTO_FAULT", "no_write")
        # The agent's tool call, as langchain hands it to the middleware.
        tool_call: dict[str, Any] = {"name": "ScheduleLeaveAPI", "args": dict(self.ARGS), "id": "llm-call-1"}
        request = ToolCallRequest(tool_call=tool_call, tool=None, state={}, runtime=None)

        middleware = ProvenanceMiddleware(tools=["ScheduleLeaveAPI"])
        result: Any = asyncio.run(middleware.awrap_tool_call(request, self.run_tool))

        # The agent sees the tool's (false) success, untouched: the verdict is not fed back.
        assert "submitted" in result.content
        # The key was cleared after the call, so it cannot leak into the next one.
        assert IdempotencyContext.KEY.get() is None

        # The three nodes for this call, in order, all carrying the same key.
        graph: ProvenanceGraph = ProvenanceGraph.active()
        call, reply, verification = graph.nodes[-3:]
        assert [call.get("kind"), reply.get("kind"), verification.get("kind")] == [
            "tool_call",
            "tool_reply",
            "verification",
        ]
        key: str = call.get("data").get("idempotency_key")
        assert reply.get("data").get("idempotency_key") == key == verification.get("data").get("idempotency_key")
        assert call.get("data").get("llm_call_id") == "llm-call-1"

        # The verdict: caught, and linked back to the call it checked, so nothing is left pending.
        assert verification.get("data").get("verdict") == "not_verified"
        assert "tool reported success but no row was written" in verification.get("data").get("problems")
        assert call.get("hash") in verification.get("parents")
        assert not graph.pending()

        # The anchor log holds the graph's newest hash, and the graph checks out against it.
        assert AnchorLog.latest(graph.run_id) == graph.head()
        assert graph.intact(anchor=AnchorLog.latest(graph.run_id))

    @staticmethod
    async def failing_layer(request: ToolCallRequest) -> ToolMessage:
        """Stands in for a failure outside the tool (langchain, another middleware); neuro-san catches the tool's."""
        raise RuntimeError("tool node failed")

    def test_verdict_is_filed_in_sly_data_under_the_call_id(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The intent monitor reads the verdict from sly_data, by call id; the agent's reply stays the tool's own."""
        # Setup: the tool says it booked but writes no row, so the check has a failure to file.
        monkeypatch.setenv("PTO_FAULT", "no_write")
        # Stands in for the turn's sly_data. The middleware keeps this same dict, not a copy,
        # so whatever it writes shows up here.
        sly_data: dict[str, Any] = {}
        # The booking as the LLM asked for it. "id" is the provider's tool call id, the key the verdict is filed under.
        tool_call: dict[str, Any] = {"name": "ScheduleLeaveAPI", "args": dict(self.ARGS), "id": "llm-call-1"}
        request = ToolCallRequest(tool_call=tool_call, tool=None, state={}, runtime=None)

        # Step: run the booking through the middleware, which checks the database and files the verdict.
        middleware = ProvenanceMiddleware(tools=["ScheduleLeaveAPI"], sly_data=sly_data)
        result: Any = asyncio.run(middleware.awrap_tool_call(request, self.run_tool))

        # Check: the test never wrote sly_data. file_verdict filled it in place, under the call's id,
        # which is where the intent monitor looks for it.
        filed: dict[str, Any] = sly_data.get(ProvenanceMiddleware.VERDICTS_KEY, {}).get("llm-call-1", {})
        assert filed.get("verdict") == "not_verified"
        # The reason comes with the verdict, so a held booking can show it.
        assert filed.get("problems") == ["tool reported success but no row was written"]
        # The agent gets the tool's own reply: the verdict goes to sly_data only, never to the agent.
        assert "not_verified" not in result.content

    def test_a_call_that_raises_outside_the_tool_is_recorded_and_left_pending(self) -> None:
        """
        neuro-san turns an exception inside a coded tool into an "Error: …" reply, so the middleware sees that as an
        honest error. An exception from the layers around the tool does reach it: the middleware must record it as
        the call's reply, keep the graph anchored and saved, leave the call pending, and pass the error on.
        """
        tool_call: dict[str, Any] = {"name": "ScheduleLeaveAPI", "args": dict(self.ARGS), "id": "llm-call-1"}
        request = ToolCallRequest(tool_call=tool_call, tool=None, state={}, runtime=None)

        with pytest.raises(RuntimeError, match="tool node failed"):
            asyncio.run(ProvenanceMiddleware(tools=["ScheduleLeaveAPI"]).awrap_tool_call(request, self.failing_layer))

        graph: ProvenanceGraph = ProvenanceGraph.active()
        call, reply = graph.nodes[-2:]
        assert [call.get("kind"), reply.get("kind")] == ["tool_call", "tool_reply"]
        assert reply.get("data").get("raised") == "RuntimeError: tool node failed"
        assert graph.pending() == [call.get("hash")]
        assert graph.intact(anchor=AnchorLog.latest(graph.run_id))
        saved: dict[str, Any] = json.loads(ProvenanceMiddleware.LIVE_RECORD.read_text(encoding="utf-8"))
        assert saved.get("head") == graph.head()
        assert IdempotencyContext.KEY.get() is None

    def test_without_a_runner_the_first_call_starts_and_saves_the_graph(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """
        In the studio UI no runner calls ProvenanceGraph.reset(). The first watched call must start a graph itself,
        and save it after verifying, so a separate process can read it.
        """
        monkeypatch.setattr(ProvenanceGraph, "_active", None)  # as in a freshly started server: no graph yet
        tool_call: dict[str, Any] = {"name": "ScheduleLeaveAPI", "args": dict(self.ARGS), "id": "llm-call-1"}
        request = ToolCallRequest(tool_call=tool_call, tool=None, state={}, runtime=None)

        asyncio.run(ProvenanceMiddleware(tools=["ScheduleLeaveAPI"]).awrap_tool_call(request, self.run_tool))

        graph: ProvenanceGraph = ProvenanceGraph.active()  # started by the call: no RuntimeError
        saved: dict[str, Any] = json.loads(ProvenanceMiddleware.LIVE_RECORD.read_text(encoding="utf-8"))
        assert saved.get("head") == graph.head()
        assert saved.get("nodes")[-1].get("data").get("verdict") == "verified"

    def test_overlapping_writes_leave_the_anchor_and_the_saved_record_in_step(self) -> None:
        """
        neuro-san runs sessions on several threads. Many calls adding nodes and writing out at once must still end
        with the anchor log, the saved file and the graph all at the same newest node, and the record intact.
        """
        graph: ProvenanceGraph = ProvenanceGraph.reset()
        with ThreadPoolExecutor(max_workers=8) as pool:
            for result in [pool.submit(self.add_and_persist, graph, number) for number in range(40)]:
                result.result()  # re-raises anything a thread raised

        saved: ProvenanceGraph = ProvenanceGraph.load(ProvenanceMiddleware.LIVE_RECORD)
        assert AnchorLog.latest(graph.run_id) == graph.head() == saved.head()
        assert saved.intact(anchor=AnchorLog.latest(graph.run_id))
        assert not list(ProvenanceMiddleware.LIVE_RECORD.parent.glob("*.tmp"))  # no temporary file left behind

    @staticmethod
    def add_and_persist(graph: ProvenanceGraph, number: int) -> None:
        """One thread's call: a node on its own employee's branch, then the anchor and the save."""
        graph.extend(f"E-{number % 4}", "ScheduleLeaveAPI", "tool_call", {"number": number})
        ProvenanceMiddleware.persist(graph)
