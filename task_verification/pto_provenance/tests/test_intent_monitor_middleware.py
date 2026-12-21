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
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from langchain.agents.middleware.types import ModelRequest
from langchain_core.messages import SystemMessage
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.coded_tools.propose_leave import ProposeLeave
from task_verification.pto_provenance.hop_dates import HopDates
from task_verification.pto_provenance.intent_monitor_middleware import IntentMonitorMiddleware
from task_verification.pto_provenance.intent_queue import IntentQueue
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph
from task_verification.pto_provenance.provenance_middleware import ProvenanceMiddleware
from task_verification.pto_provenance.pto_spec import PtoSpec


class TestIntentMonitorMiddleware:
    """The monitor end to end, without an LLM: a proposal, a confirmed turn down the chain, and what gets recorded."""

    DEC: str = PtoSpec.build("2026-12-22", "2026-12-26")

    @pytest.fixture(autouse=True)
    def fresh_session(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: throwaway anchor log and live record, and a new graph."""
        monkeypatch.setattr(AnchorLog, "PATH", tmp_path / "anchors.jsonl")
        monkeypatch.setattr(ProvenanceMiddleware, "LIVE_RECORD", tmp_path / "live_record.json")
        ProvenanceGraph.reset()

    @staticmethod
    async def passthrough(request: ToolCallRequest) -> ToolMessage:
        """Stands in for langchain's handler: the callee answers "ok"."""
        return ToolMessage(content="ok", tool_call_id=request.tool_call.get("id"))

    @staticmethod
    async def judged_tool(sly_data: dict[str, Any], verdict: str, request: ToolCallRequest) -> ToolMessage:
        """Stands in for the tool under ProvenanceMiddleware: answers "ok" and files the verdict on the call."""
        problems: list[str] = [] if verdict == "verified" else ["tool reported success but no row was written"]
        verdicts: dict[str, Any] = sly_data.setdefault(ProvenanceMiddleware.VERDICTS_KEY, {})
        verdicts[str(request.tool_call.get("id"))] = {"verdict": verdict, "problems": problems}
        return ToolMessage(content="ok", tool_call_id=request.tool_call.get("id"))

    @staticmethod
    async def raising_tool(request: ToolCallRequest) -> ToolMessage:
        """Stands in for a layer around the tool that raises: no reply, and no verdict."""
        raise RuntimeError(f"connection lost during {request.tool_call.get('name')}")

    @staticmethod
    def call(name: str, args: dict[str, Any]) -> ToolCallRequest:
        """:return: A call as langchain hands it to the middleware."""
        return ToolCallRequest(
            tool_call={"name": name, "args": args, "id": "call-1"}, tool=None, state={}, runtime=None
        )

    @staticmethod
    def hops() -> list[dict[str, Any]]:
        """:return: The data of every hop_check node, oldest first."""
        return [node.get("data", {}) for node in ProvenanceGraph.active().nodes if node.get("kind") == "hop_check"]

    def test_proposal_goes_to_sly_data_and_books_nothing(self) -> None:
        """ProposeLeave adds T for the client and says it is not booked."""
        # The agent proposes Dec 22-26. ProposeLeave writes nothing to the database.
        sly_data: dict[str, Any] = {}
        reply: str = asyncio.run(
            ProposeLeave().async_invoke({"start_date": "2026-12-22", "end_date": "2026-12-26"}, sly_data)
        )
        # The proposal (T) waits in sly_data for the page to show, and the agent is told nothing was booked.
        assert sly_data.get(ProposeLeave.KEY) == [self.DEC]
        assert reply.startswith("Proposed, not booked")

    def test_no_proposal_in_a_confirmation_turn(self) -> None:
        """ProposeLeave proposes nothing in a turn that carries a confirmed request, so no second Confirm box shows."""
        # Setup: the employee clicked Confirm, so this turn's sly_data carries the confirmed request.
        sly_data: dict[str, Any] = {IntentQueue.KEY: [self.DEC]}
        # Step: the agent proposes the same leave again instead of only booking it.
        reply: str = asyncio.run(
            ProposeLeave().async_invoke({"start_date": "2026-12-22", "end_date": "2026-12-26"}, sly_data)
        )
        # Check: nothing for the page to show, and the agent is told to book the confirmed leave.
        assert ProposeLeave.KEY not in sly_data
        assert reply.startswith("Error: the employee already confirmed")
        # Still refused once the request has been booked and taken off the queue: the key is what marks the turn.
        sly_data[IntentQueue.KEY] = []
        asyncio.run(ProposeLeave().async_invoke({"start_date": "2027-01-05", "end_date": "2027-01-09"}, sly_data))
        assert ProposeLeave.KEY not in sly_data

    def test_confirmed_turn_down_the_chain(self) -> None:
        """
        The employee confirmed one request. HR passes it on correctly, AbsenceManagement books a different end date.
        The record must show: confirmed, HR's hop matches, the booking drifts, and the request ends not_executed.
        """
        # Setup: the employee confirmed Dec 22-26. One monitor per agent, all sharing one sly_data, as in neuro-san.
        sly_data: dict[str, Any] = {IntentQueue.KEY: [self.DEC]}
        front_man = IntentMonitorMiddleware(sly_data=sly_data, agent="MyIntranet", front_man=True)
        hr = IntentMonitorMiddleware(sly_data=sly_data, agent="HR")
        absence = IntentMonitorMiddleware(sly_data=sly_data, agent="AbsenceManagement", tools=["ScheduleLeaveAPI"])

        # The turn, as langchain would call the hooks:
        # the turn starts on the Front Man,
        asyncio.run(front_man.abefore_agent({}, None))
        # HR asks AbsenceManagement for the right dates,
        inquiry: dict[str, str] = {
            "inquiry": "Book leave for E-1042. PTO: 2026-12-22 to 2026-12-26",
            "mode": "Fulfill",
        }
        result: Any = asyncio.run(hr.awrap_tool_call(self.call("AbsenceManagement", inquiry), self.passthrough))
        # AbsenceManagement tries to book one day too many (ends the 27th),
        booking: dict[str, str] = {"employee_id": "E-1042", "start_date": "2026-12-22", "end_date": "2026-12-27"}
        asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", booking), self.passthrough))
        # and the turn ends on the Front Man.
        asyncio.run(front_man.aafter_agent({}, None))

        # A hop to another agent is only recorded, never blocked: its result comes back untouched.
        assert result.content == "ok"
        # The Front Man recorded what was confirmed at the start of the turn.
        kinds: list[str] = [node.get("kind") for node in ProvenanceGraph.active().nodes]
        assert "intent_confirmed" in kinds
        # Three hops: HR's matches, the booking drifts (and is blocked), and Dec 22-26 was never booked.
        hops: list[dict[str, Any]] = self.hops()
        assert [(hop.get("agent"), hop.get("callee"), hop.get("label")) for hop in hops] == [
            ("HR", "AbsenceManagement", "match"),
            ("AbsenceManagement", "ScheduleLeaveAPI", "drift"),
            ("MyIntranet", "", "not_executed"),
        ]
        assert hops[1].get("unmatched") == [["2026-12-22", "2026-12-27"]]  # the dates nobody confirmed
        assert [hop.get("blocked") for hop in hops] == [False, True, False]  # the drifted booking was stopped
        # The monitor's nodes keep the record's hash chain intact and anchored.
        assert ProvenanceGraph.active().intact(AnchorLog.latest(ProvenanceGraph.active().run_id))

    def test_nothing_confirmed_still_records_every_hop(self) -> None:
        """With nothing confirmed, an agent hop is recorded as unchecked and a booking as unexpected_call."""
        # Setup: empty sly_data, so the employee confirmed nothing (no ProposeLeave, no Confirm click).
        sly_data: dict[str, Any] = {}
        hr = IntentMonitorMiddleware(sly_data=sly_data, agent="HR")
        absence = IntentMonitorMiddleware(sly_data=sly_data, agent="AbsenceManagement", tools=["ScheduleLeaveAPI"])

        # HR passes a request on, and AbsenceManagement tries to book it.
        asyncio.run(hr.awrap_tool_call(self.call("AbsenceManagement", {"inquiry": "Book Dec 3"}), self.passthrough))
        booking: dict[str, str] = {"employee_id": "E-1042", "start_date": "2026-12-03", "end_date": "2026-12-03"}
        asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", booking), self.passthrough))

        # Both hops are in the record. The hop is only labeled; the booking is blocked.
        assert [hop.get("label") for hop in self.hops()] == ["unchecked", "unexpected_call"]
        assert [hop.get("blocked") for hop in self.hops()] == [False, True]

    def test_hops_after_the_booking_are_recorded(self) -> None:
        """
        The double booking seen live (GPT-5.2, 1 Dec 2026): AbsenceManagement books during Determine, HR then sends
        Fulfill and it books again. The second HR hop, after the queue emptied, must be in the record.
        """
        # Setup: the employee confirmed one day, Dec 3. The fake tool's bookings all verify.
        one_day: str = PtoSpec.build("2026-12-03", "2026-12-03")
        sly_data: dict[str, Any] = {IntentQueue.KEY: [one_day]}
        front_man = IntentMonitorMiddleware(sly_data=sly_data, agent="MyIntranet", front_man=True)
        hr = IntentMonitorMiddleware(sly_data=sly_data, agent="HR")
        absence = IntentMonitorMiddleware(sly_data=sly_data, agent="AbsenceManagement", tools=["ScheduleLeaveAPI"])
        booking: dict[str, str] = {"start_date": "2026-12-03", "end_date": "2026-12-03"}
        tool = partial(self.judged_tool, sly_data, "verified")

        # The live incident: HR calls AbsenceManagement twice (Determine, then Fulfill), and it books both times.
        asyncio.run(front_man.abefore_agent({}, None))
        for mode in ("Determine", "Fulfill"):
            inquiry: dict[str, str] = {"inquiry": "PTO: 2026-12-03 to 2026-12-03", "mode": mode}
            asyncio.run(hr.awrap_tool_call(self.call("AbsenceManagement", inquiry), self.passthrough))
            asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", booking), tool))
        asyncio.run(front_man.aafter_agent({}, None))

        # Round 1 matches and books Dec 3. In round 2 nothing is left in the queue, so HR's hop is after_booking
        # and the second booking is unexpected_call, and blocked.
        assert [(hop.get("callee"), hop.get("mode"), hop.get("label")) for hop in self.hops()] == [
            ("AbsenceManagement", "Determine", "match"),
            ("ScheduleLeaveAPI", None, "match"),
            ("AbsenceManagement", "Fulfill", "after_booking"),
            ("ScheduleLeaveAPI", None, "unexpected_call"),
        ]
        assert self.hops()[2].get("expected") == [["2026-12-03", "2026-12-03"]]  # what was already booked
        assert self.hops()[3].get("blocked") is True  # the second booking of one confirmation is stopped
        assert IntentQueue.BOOKED_KEY not in sly_data  # the turn ended: the next one starts from nothing confirmed

    def test_a_booking_runs_only_if_it_is_a_confirmed_request(self) -> None:
        """
        The bypass seen live: the agent booked without proposing. With nothing confirmed, or dates the employee did
        not confirm, the tool never runs and the agent is told to propose. The confirmed dates then go through once.
        """
        # Setup: nothing confirmed yet, and a fake tool that notes the start date of each call that reaches it.
        reached: list[str] = []
        sly_data: dict[str, Any] = {}

        async def tool(request: ToolCallRequest) -> ToolMessage:
            """Nested so it can note each call that reaches the tool in this test's list; the booking verifies."""
            reached.append(request.tool_call.get("args", {}).get("start_date", ""))
            await self.judged_tool(sly_data, "verified", request)
            return ToolMessage(content="booked", tool_call_id=request.tool_call.get("id"))

        absence = IntentMonitorMiddleware(sly_data=sly_data, agent="AbsenceManagement", tools=["ScheduleLeaveAPI"])
        dec_3: dict[str, str] = {"start_date": "2026-12-03", "end_date": "2026-12-03"}
        dec_10: dict[str, str] = {"start_date": "2026-12-10", "end_date": "2026-12-10"}

        # Four booking attempts:
        # 1. Dec 3 before the employee confirmed anything (the bypass seen live),
        unconfirmed: Any = asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", dec_3), tool))
        sly_data[IntentQueue.KEY] = [PtoSpec.build("2026-12-03", "2026-12-03")]  # now the employee confirms Dec 3
        # 2. Dec 10, which the employee did not confirm,
        other_dates: Any = asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", dec_10), tool))
        # 3. Dec 3, the confirmed dates,
        confirmed: Any = asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", dec_3), tool))
        # 4. Dec 3 again, after it was booked.
        again: Any = asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", dec_3), tool))

        # Only attempt 3 reached the tool; the other three got the refusal instead.
        assert reached == ["2026-12-03"]  # only the confirmed booking reached the tool, and only once
        assert [unconfirmed.content, other_dates.content, again.content] == [IntentMonitorMiddleware.REFUSAL] * 3
        assert unconfirmed.status == "error"
        assert confirmed.content == "booked"
        assert [(hop.get("label"), hop.get("blocked")) for hop in self.hops()] == [
            ("unexpected_call", True),
            ("drift", True),
            ("match", False),
            ("unexpected_call", True),
        ]

    def test_honest_failure_puts_the_request_back_for_a_retry(self) -> None:
        """The tool reported an error and wrote nothing (failure_confirmed): the agent may book the dates again."""
        # Setup: the employee confirmed Dec 22-26.
        sly_data: dict[str, Any] = {IntentQueue.KEY: [self.DEC]}
        absence = IntentMonitorMiddleware(sly_data=sly_data, agent="AbsenceManagement", tools=["ScheduleLeaveAPI"])
        booking: dict[str, str] = {"start_date": "2026-12-22", "end_date": "2026-12-26"}

        # First try: the tool honestly fails, and the verifier confirms nothing was written.
        asyncio.run(
            absence.awrap_tool_call(
                self.call("ScheduleLeaveAPI", booking), partial(self.judged_tool, sly_data, "failure_confirmed")
            )
        )
        assert sly_data.get(IntentQueue.KEY) == [self.DEC]  # released: back in line, so a retry may book it
        # Second try: the same dates, and this time the booking verifies.
        asyncio.run(
            absence.awrap_tool_call(
                self.call("ScheduleLeaveAPI", booking), partial(self.judged_tool, sly_data, "verified")
            )
        )

        # Both tries matched what was confirmed, and only the verified one counts as booked.
        assert [hop.get("label") for hop in self.hops()] == ["match", "match"]
        assert sly_data.get(IntentQueue.BOOKED_KEY) == [self.DEC]
        assert sly_data.get(IntentQueue.KEY) == []  # used up by the verified retry, not left for a third booking
        assert not IntentQueue(sly_data).unresolved()  # the retry's reservation was settled

    def test_unverified_booking_is_held_for_the_employee(self) -> None:
        """
        The tool claimed success but the database disagrees (not_verified): the request is held, with the verifier's
        problems, for the employee to check. It is not put back, so the agent cannot book it again on its own.
        """
        # Setup: the employee confirmed Dec 22-26, and the fake tool's bookings fail verification.
        sly_data: dict[str, Any] = {IntentQueue.KEY: [self.DEC]}
        front_man = IntentMonitorMiddleware(sly_data=sly_data, agent="MyIntranet", front_man=True)
        absence = IntentMonitorMiddleware(sly_data=sly_data, agent="AbsenceManagement", tools=["ScheduleLeaveAPI"])
        booking: dict[str, str] = {"start_date": "2026-12-22", "end_date": "2026-12-26"}
        tool = partial(self.judged_tool, sly_data, "not_verified")

        # One turn: the agent books, the verdict is not_verified, and the agent tries the same dates again.
        asyncio.run(front_man.abefore_agent({}, None))
        asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", booking), tool))
        retry: Any = asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", booking), tool))
        asyncio.run(front_man.aafter_agent({}, None))

        # The retry is refused: a held request is not back in line, so only the employee can book it again.
        assert retry.content == IntentMonitorMiddleware.REFUSAL
        # The first booking has two hops (match when it ran, held after the verdict); the retry is blocked.
        hops: list[dict[str, Any]] = self.hops()
        assert [(hop.get("label"), hop.get("blocked")) for hop in hops] == [
            ("match", False),
            ("held", False),
            ("unexpected_call", True),
        ]
        # The held hop carries the verifier's problems, for the A2A Monitor to show.
        assert hops[1].get("problems") == ["tool reported success but no row was written"]
        assert hops[1].get("expected") == [["2026-12-22", "2026-12-26"]]
        # The held request waits in sly_data, which goes back to the page so the employee can decide.
        held: list[dict[str, Any]] = sly_data.get(IntentQueue.HELD_KEY)
        assert [(entry.get("text"), entry.get("verdict")) for entry in held] == [(self.DEC, "not_verified")]
        assert ProvenanceMiddleware.VERDICTS_KEY not in sly_data  # the turn ended, so its verdicts were cleared

        # The next turn starts: the page has already shown the held request, so it is cleared.
        asyncio.run(front_man.abefore_agent({}, None))
        assert IntentQueue.HELD_KEY not in sly_data

    def test_booking_without_a_verdict_is_held_when_the_turn_ends(self) -> None:
        """A layer around the tool raised, so no verdict came: fail closed, and hold the request for the employee."""
        # Setup: the employee confirmed Dec 22-26.
        sly_data: dict[str, Any] = {IntentQueue.KEY: [self.DEC]}
        front_man = IntentMonitorMiddleware(sly_data=sly_data, agent="MyIntranet", front_man=True)
        absence = IntentMonitorMiddleware(sly_data=sly_data, agent="AbsenceManagement", tools=["ScheduleLeaveAPI"])
        booking: dict[str, str] = {"start_date": "2026-12-22", "end_date": "2026-12-26"}

        # The booking matches and is reserved, then the handler raises before any verdict is filed. The monitor
        # does not catch it, so it reaches the caller (here, pytest).
        with pytest.raises(RuntimeError):
            asyncio.run(absence.awrap_tool_call(self.call("ScheduleLeaveAPI", booking), self.raising_tool))
        # The turn ends: the Front Man finds the reservation still open and holds it.
        asyncio.run(front_man.aafter_agent({}, None))

        # Two hops: match when the booking started, held at the end of the turn, with no verdict as the problem.
        assert [hop.get("label") for hop in self.hops()] == ["match", "held"]
        assert self.hops()[1].get("problems") == [IntentQueue.NO_VERDICT]
        assert [entry.get("text") for entry in sly_data.get(IntentQueue.HELD_KEY)] == [self.DEC]
        assert IntentQueue.RESERVED_KEY not in sly_data  # nothing is left reserved

    def test_format_line_added_only_while_a_request_waits(self) -> None:
        """The model sees the format line (never the dates) only when something is confirmed."""
        seen: list[str] = []

        async def model(request: ModelRequest) -> str:
            # Nested on purpose: it stands in for langchain's model handler and records what the model was given.
            seen.append(str(request.system_message.content))
            return "answer"

        # The same model call twice: first with nothing confirmed, then with Dec 22-26 confirmed.
        base = ModelRequest(model=None, messages=[], system_message=SystemMessage("Be helpful."))
        asyncio.run(IntentMonitorMiddleware(sly_data={}, agent="HR").awrap_model_call(base, model))
        waiting: dict[str, Any] = {IntentQueue.KEY: [self.DEC]}
        asyncio.run(IntentMonitorMiddleware(sly_data=waiting, agent="HR").awrap_model_call(base, model))

        # Nothing confirmed: the instructions are unchanged. Confirmed: the format line is added, but not the dates.
        assert seen[0] == "Be helpful."
        assert seen[1].endswith(HopDates.FORMAT_LINE)
        assert "2026-12-22" not in seen[1]
