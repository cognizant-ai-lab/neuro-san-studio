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
import logging
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from apps.task_verification.agent_chat import AgentChat
from apps.task_verification.demo_snapshot import DemoSnapshot
from apps.task_verification.record_tamperer import RecordTamperer
from apps.task_verification.verifier_app import VerifierApp
from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.coded_tools.schedule_pto import SchedulePto
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.intent_monitor_middleware import IntentMonitorMiddleware
from task_verification.pto_provenance.intent_queue import IntentQueue
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph
from task_verification.pto_provenance.provenance_middleware import ProvenanceMiddleware


class TestDemoSnapshot:
    """
    The demo page reads a record a forger may have edited into any shape: it must show the damage, never fail on it.

    Each test books one real call through the middleware, then damages the saved record the way the page's node
    editor does (RecordTamperer.edit), and reads it back the way the page does (DemoSnapshot, VerifierApp).
    """

    ARGS: dict[str, str] = {"employee_id": "E-1042", "start_date": "2026-12-03", "end_date": "2026-12-03"}

    @pytest.fixture(autouse=True)
    def fresh_files(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: throwaway files, a server that has seen no graph yet, and one booked call."""
        record: Path = tmp_path / "live_record.json"
        monkeypatch.setattr(HrDatabase, "PATH", tmp_path / "hr.db")
        monkeypatch.setattr(AnchorLog, "PATH", tmp_path / "anchors.jsonl")
        monkeypatch.setattr(ProvenanceMiddleware, "LIVE_RECORD", record)
        monkeypatch.setattr(VerifierApp, "RECORD", record)
        monkeypatch.setattr(ProvenanceGraph, "_active", None)
        monkeypatch.setattr(ProvenanceMiddleware, "_in_use", None)
        monkeypatch.delenv("PTO_FAULT", raising=False)
        HrDatabase.reset()
        tool_call: dict[str, Any] = {"name": "ScheduleLeaveAPI", "args": dict(self.ARGS), "id": "llm-call"}
        request = ToolCallRequest(tool_call=tool_call, tool=None, state={}, runtime=None)
        asyncio.run(ProvenanceMiddleware(tools=["ScheduleLeaveAPI"]).awrap_tool_call(request, self.run_tool))

    @staticmethod
    async def run_tool(request: ToolCallRequest) -> ToolMessage:
        """Stands in for langchain's handler: runs the real tool and wraps its reply the way langchain does."""
        reply: Any = await SchedulePto().async_invoke(request.tool_call.get("args"), {})
        return ToolMessage(content=str(reply), tool_call_id=request.tool_call.get("id"))

    @staticmethod
    def edit(kind: str, change: dict[str, Any]) -> int:
        """
        Change fields of the first node of this kind, as the page's node editor does (hashes left alone).

        :return: The node's index.
        """
        record: dict[str, Any] = json.loads(ProvenanceMiddleware.LIVE_RECORD.read_text(encoding="utf-8"))
        nodes: list[dict[str, Any]] = record.get("nodes")
        index: int = next(i for i, node in enumerate(nodes) if node.get("kind") == kind)
        data: dict[str, Any] = {**nodes[index].get("data", {}), **change}
        RecordTamperer(ProvenanceMiddleware.LIVE_RECORD).edit(index, nodes[index].get("hash"), data, "edit")
        return index

    @staticmethod
    def monitor_turn() -> None:
        """Record one turn the way the intent monitor does: the employee's confirmed request, then one matching hop."""
        dates: list[str] = ["2026-12-03", "2026-12-03"]
        confirmed: dict[str, Any] = {
            "text": "request: pto\nstart_date: 2026-12-03\nend_date: 2026-12-03",
            "dates": dates,
        }
        hop: dict[str, Any] = {
            "agent": "HR",
            "callee": "AbsenceManagement",
            "booking": False,
            "mode": "Fulfill",
            "label": "match",
            "found": [dates],
            "expected": [dates],
            "unmatched": [],
            "blocked": False,
        }
        IntentMonitorMiddleware(agent="MyIntranet").record("intent_confirmed", {"requests": [confirmed]})
        IntentMonitorMiddleware(agent="HR").record("hop_check", hop)

    @staticmethod
    def snapshot() -> dict[str, Any]:
        """:return: The page's view of the saved record."""
        return DemoSnapshot(ProvenanceMiddleware.LIVE_RECORD).build()

    def test_genuine_record_has_no_damage(self) -> None:
        """Untouched, every node reads and the re-check judges the call again."""
        state: dict[str, Any] = self.snapshot()
        assert state.get("record_error") is None
        assert all(not node.get("malformed") for node in state.get("record").get("nodes"))
        call: dict[str, Any] = state.get("calls")[0]
        assert call.get("damaged") == []
        assert call.get("recheck").get("verdict") == "verified"

    def test_null_args_is_shown_as_damage(self) -> None:
        """The reported case: a tool_call saved with "args": null. The page lists it as damaged, not fails on it."""
        index: int = self.edit("tool_call", {"args": None})
        state: dict[str, Any] = self.snapshot()
        node: dict[str, Any] = state.get("record").get("nodes")[index]
        assert node.get("malformed") == ["args is null, expected an object"]
        assert node.get("label") == "malformed: args is null, expected an object"
        assert node.get("data").get("args", "missing") is None  # as on disk, so the editor can put it right
        call: dict[str, Any] = state.get("calls")[0]
        assert call.get("damaged") == ["tool_call: args is null, expected an object"]
        # The re-check is skipped: judging what is left would be a verdict about a request nobody made.
        assert call.get("recheck").get("verdict") == "unreadable"

    def test_wrong_types_in_a_verification_are_each_named(self) -> None:
        """A key that is not text and rows that are not a list: both named, and the call is still listed."""
        self.edit("verification", {"idempotency_key": 5, "rows": None})
        call: dict[str, Any] = self.snapshot().get("calls")[0]
        assert call.get("damaged") == [
            "verification: idempotency_key is a number, expected text",
            "verification: rows is null, expected a list",
        ]
        assert call.get("key") == ""
        assert call.get("rows") == []

    def test_data_that_is_not_an_object_is_shown_as_damage(self) -> None:
        """A hand edit of the file can replace a node's whole data; the editor cannot, so write the file directly."""
        record: dict[str, Any] = json.loads(ProvenanceMiddleware.LIVE_RECORD.read_text(encoding="utf-8"))
        index: int = next(i for i, node in enumerate(record.get("nodes")) if node.get("kind") == "tool_reply")
        record.get("nodes")[index]["data"] = None
        ProvenanceMiddleware.LIVE_RECORD.write_text(json.dumps(record), encoding="utf-8")
        state: dict[str, Any] = self.snapshot()
        assert state.get("record").get("nodes")[index].get("malformed") == ["data is null, expected an object"]
        assert state.get("calls")[0].get("damaged") == []  # the reply is found by its key, which is gone with data

    def test_app_keeps_updating_when_the_record_cannot_be_read(self, caplog: pytest.LogCaptureFixture) -> None:
        """
        A shape the snapshot does not handle (a node that is not an object) gives a state without the record and the
        reason, so the watcher keeps running and the controls keep working; the error is logged once, not every tick.
        """
        record: dict[str, Any] = json.loads(ProvenanceMiddleware.LIVE_RECORD.read_text(encoding="utf-8"))
        record.get("nodes")[0] = 5
        ProvenanceMiddleware.LIVE_RECORD.write_text(json.dumps(record), encoding="utf-8")
        app: VerifierApp = VerifierApp(AgentChat("localhost", 0))
        with caplog.at_level(logging.ERROR):
            state: dict[str, Any] = app.build_state()
            app.build_state()
        assert state.get("record") is None
        assert state.get("calls") == []
        assert state.get("record_error").startswith("AttributeError")
        assert state.get("database").get("requests")  # the rest of the page still shows
        assert len(caplog.records) == 1

    def test_app_waits_for_a_half_written_record(self) -> None:
        """A file caught mid-write is not damage: the app sends nothing, and the next tick reads it whole."""
        ProvenanceMiddleware.LIVE_RECORD.write_text('{"nodes": [', encoding="utf-8")
        assert VerifierApp(AgentChat("localhost", 0)).build_state() is None

    def test_genuine_monitor_record_has_no_damage(self) -> None:
        """Untouched, the A2A Monitor shows the confirmed request and the hop with the label it was given."""
        self.monitor_turn()
        confirmed, hop = self.snapshot().get("hops")
        assert confirmed.get("malformed") == []
        assert confirmed.get("requests")[0].get("dates") == ["2026-12-03", "2026-12-03"]
        assert hop.get("malformed") == []
        assert hop.get("label") == "match"
        assert hop.get("blocked") is False

    def test_blocked_booking_is_shown_as_blocked(self) -> None:
        """A booking the monitor stopped keeps its label (why) and is marked blocked, so the page can say so."""
        dates: list[str] = ["2026-12-03", "2026-12-03"]
        hop: dict[str, Any] = {
            "agent": "AbsenceManagement",
            "callee": "ScheduleLeaveAPI",
            "booking": True,
            "mode": None,
            "label": "unexpected_call",
            "found": [dates],
            "expected": [],
            "unmatched": [dates],
            "blocked": True,
        }
        IntentMonitorMiddleware(agent="AbsenceManagement").record("hop_check", hop)
        shown: dict[str, Any] = self.snapshot().get("hops")[0]
        assert (shown.get("label"), shown.get("blocked"), shown.get("malformed")) == ("unexpected_call", True, [])

    def test_held_booking_is_shown_with_the_verifiers_problems(self) -> None:
        """A booking that ran but was not verified is held, and the page shows the verifier's problems with it."""
        dates: list[str] = ["2026-12-03", "2026-12-03"]
        hop: dict[str, Any] = {
            "agent": "AbsenceManagement",
            "callee": "ScheduleLeaveAPI",
            "booking": True,
            "mode": None,
            "label": "held",
            "found": [dates],
            "expected": [dates],
            "unmatched": [],
            "problems": ["tool reported success but no row was written"],
            "blocked": False,
        }
        IntentMonitorMiddleware(agent="AbsenceManagement").record("hop_check", hop)
        shown: dict[str, Any] = self.snapshot().get("hops")[0]
        assert (shown.get("label"), shown.get("blocked"), shown.get("malformed")) == ("held", False, [])
        assert shown.get("problems") == ["tool reported success but no row was written"]

    @staticmethod
    def book(
        monitor: IntentMonitorMiddleware, provenance: ProvenanceMiddleware, call_id: str, dates: list[str]
    ) -> None:
        """One booking call through both middlewares, the monitor outermost as in the HOCON, and the real tool."""
        args: dict[str, str] = {"employee_id": "E-1042", "start_date": dates[0], "end_date": dates[1]}
        request = ToolCallRequest(
            tool_call={"name": "ScheduleLeaveAPI", "args": args, "id": call_id}, tool=None, state={}, runtime=None
        )
        inner = partial(provenance.awrap_tool_call, handler=TestDemoSnapshot.run_tool)
        asyncio.run(monitor.awrap_tool_call(request, inner))

    def test_each_verdict_shows_its_own_bookings_a2a_label(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """
        A blocked attempt, then a held booking, then a verified one. The blocked attempt has a hop but no verdict, and
        the held booking has two hops, so pairing by position would show the blocked attempt's drift on the held
        booking. Pairing by tool call id gives each verdict its own booking's label.
        """
        dec: list[str] = ["2026-12-22", "2026-12-26"]
        jan: list[str] = ["2027-01-05", "2027-01-09"]
        texts: list[str] = [f"request: pto\nstart_date: {start}\nend_date: {end}" for start, end in (dec, jan)]
        sly_data: dict[str, Any] = {IntentQueue.KEY: texts}
        monitor = IntentMonitorMiddleware(sly_data=sly_data, agent="AbsenceManagement", tools=["ScheduleLeaveAPI"])
        provenance = ProvenanceMiddleware(tools=["ScheduleLeaveAPI"], sly_data=sly_data)

        self.book(monitor, provenance, "blocked", ["2026-12-23", "2026-12-26"])  # not confirmed: drift, never runs
        monkeypatch.setenv("PTO_FAULT", "no_write")  # says submitted, writes nothing: not_verified, so held
        self.book(monitor, provenance, "held", dec)
        monkeypatch.delenv("PTO_FAULT")
        self.book(monitor, provenance, "verified", jan)

        calls: list[dict[str, Any]] = self.snapshot().get("calls")
        shown: dict[str, tuple[Any, Any]] = {
            call.get("call_id"): (call.get("verdict"), call.get("a2a_label")) for call in calls
        }
        assert shown == {
            "llm-call": ("verified", None),  # the fixture's booking, made without the monitor
            "held": ("not_verified", "held"),
            "verified": ("verified", "match"),
        }

    def test_hop_with_null_dates_is_shown_as_damage(self) -> None:
        """The same damage as args: null, on a hop: the hop is labeled malformed, and its node is flagged too."""
        self.monitor_turn()
        index: int = self.edit("hop_check", {"found": None})
        state: dict[str, Any] = self.snapshot()
        hop: dict[str, Any] = state.get("hops")[1]
        assert hop.get("label") == DemoSnapshot.MALFORMED_HOP  # not "match": the evidence for it is damaged
        assert hop.get("malformed") == ["found is null, expected a list"]
        assert hop.get("found") == []
        assert state.get("record").get("nodes")[index].get("malformed") == ["found is null, expected a list"]

    def test_unreadable_items_are_named_and_the_rest_kept(self) -> None:
        """Inside a list, each item that is not a date pair is named; the readable ones still show."""
        self.monitor_turn()
        self.edit("hop_check", {"expected": [["2026-12-03", "2026-12-03"], ["2026-12-03"], None]})
        hop: dict[str, Any] = self.snapshot().get("hops")[1]
        assert hop.get("malformed") == [
            "expected[1] is a list, expected a [start, end] pair of dates",
            "expected[2] is null, expected a [start, end] pair of dates",
        ]
        assert hop.get("expected") == [["2026-12-03", "2026-12-03"]]

    def test_unreadable_confirmed_request_is_named(self) -> None:
        """A confirmed request without text and dates is left out of T on the page, and named as damage."""
        self.monitor_turn()
        self.edit("intent_confirmed", {"requests": [{"text": 5}]})
        confirmed: dict[str, Any] = self.snapshot().get("hops")[0]
        assert confirmed.get("requests") == []
        assert confirmed.get("malformed") == ["requests[0] is an object, expected an object with text and dates"]
