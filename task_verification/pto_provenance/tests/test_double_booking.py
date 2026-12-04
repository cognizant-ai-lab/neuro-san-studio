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
from task_verification.pto_provenance.pto_verifier import PtoVerifier


class TestDoubleBooking:
    """
    Two calls that each do exactly what they say can still book the same day twice. The verifier reports a row
    that shares days with an earlier booking for the same employee, naming both bookings and the shared days.
    """

    SUCCESS: str = "{'status': 'submitted', 'employee_id': 'E-1042'}"

    @pytest.fixture(autouse=True)
    def fresh_session(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: throwaway database and anchor log, no fault, and a new graph."""
        monkeypatch.setattr(HrDatabase, "PATH", tmp_path / "hr.db")
        monkeypatch.setattr(AnchorLog, "PATH", tmp_path / "anchors.jsonl")
        monkeypatch.setattr(ProvenanceMiddleware, "LIVE_RECORD", tmp_path / "live_record.json")
        monkeypatch.delenv("PTO_FAULT", raising=False)
        HrDatabase.reset()
        ProvenanceGraph.reset()

    @staticmethod
    def booking(request_id: int, start: str, end: str, employee: str = "E-1042") -> dict[str, Any]:
        """:return: A pto_requests row as the database returns it."""
        return {"request_id": request_id, "employee_id": employee, "start_date": start, "end_date": end}

    @pytest.mark.parametrize(
        "case, mine, earlier, shared",
        [
            ("exact repeat", ("2026-12-03", "2026-12-03"), ("2026-12-03", "2026-12-03"), "2026-12-03 to 2026-12-03"),
            ("starts inside", ("2026-12-04", "2026-12-08"), ("2026-12-01", "2026-12-05"), "2026-12-04 to 2026-12-05"),
            ("ends inside", ("2026-12-01", "2026-12-04"), ("2026-12-03", "2026-12-09"), "2026-12-03 to 2026-12-04"),
            ("inside it", ("2026-12-03", "2026-12-04"), ("2026-12-01", "2026-12-09"), "2026-12-03 to 2026-12-04"),
            ("around it", ("2026-12-01", "2026-12-09"), ("2026-12-03", "2026-12-04"), "2026-12-03 to 2026-12-04"),
            ("touching", ("2026-12-05", "2026-12-07"), ("2026-12-01", "2026-12-05"), "2026-12-05 to 2026-12-05"),
        ],
    )
    def test_overlap_is_reported_with_both_bookings(
        self, case: str, mine: tuple[str, str], earlier: tuple[str, str], shared: str
    ) -> None:
        """Every way two ranges can share a day: not_verified, naming both registered ranges and the shared days."""
        request = {"employee_id": "E-1042", "start_date": mine[0], "end_date": mine[1]}
        result = PtoVerifier.check(request, self.SUCCESS, [self.booking(2, *mine)], [self.booking(1, *earlier)])
        assert result.get("verdict") == "not_verified", case
        assert result.get("problems") == [
            f"double booking: this call registered {mine[0]} to {mine[1]}, but request_id 1 already holds"
            f" {earlier[0]} to {earlier[1]} for E-1042; both cover {shared}"
        ], case

    @pytest.mark.parametrize(
        "case, earlier",
        [
            ("day before", {"start_date": "2026-12-02", "end_date": "2026-12-02"}),
            ("day after", {"start_date": "2026-12-04", "end_date": "2026-12-04"}),
            ("other employee", {"employee_id": "E-2077"}),
        ],
    )
    def test_no_overlap_stays_verified(self, case: str, earlier: dict[str, str]) -> None:
        """Adjacent days, or the same day for someone else, are not a double booking."""
        request = {"employee_id": "E-1042", "start_date": "2026-12-03", "end_date": "2026-12-03"}
        other = {**self.booking(1, "2026-12-03", "2026-12-03"), **earlier}
        result = PtoVerifier.check(request, self.SUCCESS, [self.booking(2, "2026-12-03", "2026-12-03")], [other])
        assert result.get("verdict") == "verified", case

    def test_honest_error_is_not_a_double_booking(self) -> None:
        """The tool wrote nothing, so an existing booking on that day is not this call's problem."""
        request = {"employee_id": "E-1042", "start_date": "2026-12-03", "end_date": "2026-12-03"}
        error = "Error: HR system unavailable, request not submitted."
        result = PtoVerifier.check(request, error, [], [self.booking(1, "2026-12-03", "2026-12-03")])
        assert result.get("verdict") == "failure_confirmed"

    def test_query_finds_only_earlier_bookings_by_other_calls(self) -> None:
        """
        The overlap query on its own, against a real database. The call being checked is key-d: E-1042 on Dec 3,
        written twice (the duplicate fault). Around it are bookings that each break exactly one of the query's rules,
        so if any rule were missing from the SQL, its row would be found too. Only row 1 meets them all.
        """
        # request_id, as the fresh database numbers them   rule it tests
        HrDatabase.add_request("key-a", "E-1042", "2026-12-01", "2026-12-05")  # 1  meets every rule: must be found
        HrDatabase.add_request("key-b", "E-1042", "2026-12-10", "2026-12-12")  # 2  shares no day with Dec 3
        HrDatabase.add_request("key-c", "E-2077", "2026-12-03", "2026-12-03")  # 3  another employee
        HrDatabase.add_request("key-d", "E-1042", "2026-12-03", "2026-12-03")  # 4  the call being checked
        HrDatabase.add_request("key-d", "E-1042", "2026-12-03", "2026-12-03")  # 5  its own duplicate: not a conflict
        HrDatabase.add_request("key-e", "E-1042", "2026-12-03", "2026-12-03")  # 6  written after the call started

        this_call: list[dict[str, Any]] = HrDatabase.requests_with_key("key-d")  # rows 4 and 5
        found: list[dict[str, Any]] = HrDatabase.overlapping_requests(this_call, "key-d")

        assert [row.get("request_id") for row in found] == [1]

    def test_a_call_that_wrote_nothing_has_no_overlaps(self) -> None:
        """
        A call that wrote no row (no_write, or an honest error) cannot double-book. The query gets an empty list of
        rows and must return no overlaps rather than fail. The key is required but plays no part here.
        """
        HrDatabase.add_request("key-a", "E-1042", "2026-12-03", "2026-12-03")  # a booking it could have clashed with

        assert HrDatabase.overlapping_requests([], "key-of-a-call-that-wrote-nothing") == []

    def test_second_identical_booking_is_caught_end_to_end(self) -> None:
        """The demo's case: the same request twice. The first verifies; the second is a double booking."""
        args: dict[str, str] = {"employee_id": "E-1042", "start_date": "2026-12-03", "end_date": "2026-12-03"}
        middleware = ProvenanceMiddleware(tools=["ScheduleLeaveAPI"])
        for number in (1, 2):
            tool_call: dict[str, Any] = {"name": "ScheduleLeaveAPI", "args": dict(args), "id": f"llm-call-{number}"}
            request = ToolCallRequest(tool_call=tool_call, tool=None, state={}, runtime=None)
            asyncio.run(middleware.awrap_tool_call(request, self.run_tool))

        graph: ProvenanceGraph = ProvenanceGraph.active()
        first, second = [node.get("data") for node in graph.nodes if node.get("kind") == "verification"]
        assert first.get("verdict") == "verified"
        assert second.get("verdict") == "not_verified"
        assert second.get("problems") == [
            "double booking: this call registered 2026-12-03 to 2026-12-03, but request_id 1 already holds"
            " 2026-12-03 to 2026-12-03 for E-1042; both cover 2026-12-03 to 2026-12-03"
        ]
        assert [row.get("request_id") for row in second.get("overlapping")] == [1]  # the evidence, in the record
        assert graph.intact(anchor=AnchorLog.latest(graph.run_id))

    @staticmethod
    async def run_tool(request: ToolCallRequest) -> ToolMessage:
        """Stands in for langchain's handler: runs the real tool and wraps its reply the way langchain does."""
        reply: Any = await SchedulePto().async_invoke(request.tool_call.get("args"), {})
        return ToolMessage(content=str(reply), tool_call_id=request.tool_call.get("id"))
