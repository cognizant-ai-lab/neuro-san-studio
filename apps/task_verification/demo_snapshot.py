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

import json
from pathlib import Path
from typing import Any

from apps.task_verification.hr_database_view import HrDatabaseView
from apps.task_verification.record_check import RecordCheck
from task_verification.pto_provenance.agent_fault_switch import AgentFaultSwitch
from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.coded_tools.schedule_pto import SchedulePto
from task_verification.pto_provenance.fault_switch import FaultSwitch
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph
from task_verification.pto_provenance.pto_verifier import PtoVerifier


class DemoSnapshot:
    """
    Everything the demo page shows about verification, read fresh from disk, as one JSON-ready dict.

    Like the terminal verifier (pto_provenance/verifier_console.py), it reads only the record the middleware saves,
    the anchor log, the HR database (read-only) and the fault file, and re-checks each verdict against the database.
    It does not check the record's integrity: that runs only when the presenter asks (RecordCheck). It breaks each
    call into the six steps the middleware went through.

    The record is what a forger edits (RecordTamperer), so a node's data may hold anything. A field of the wrong type
    is reported on its node and its call (malformed, damaged) and left out, never used: the page shows the damage as
    evidence instead of failing on it. The page's live updates depend on this (VerifierApp.watch).
    """

    # The type each field of a node's data must have, by node kind, for the page to read it. A missing field is
    # allowed (the page shows a default); a field of another type, null included, is damage.
    SHAPES: dict[str, dict[str, type]] = {
        "tool_call": {"args": dict},
        "tool_reply": {"idempotency_key": str},
        "verification": {"idempotency_key": str, "rows": list, "problems": list, "overlapping": list},
    }
    # JSON's names for Python's types, to say what a field holds in the words the node editor shows.
    JSON_TYPES: dict[type, str] = {
        type(None): "null",
        bool: "true or false",
        int: "a number",
        float: "a number",
        str: "text",
        list: "a list",
        dict: "an object",
    }

    def __init__(self, record_path: Path) -> None:
        """:param record_path: The graph the middleware saves after every verification."""
        self.record_path: Path = record_path

    def build(self) -> dict[str, Any]:
        """
        :return: fault, faults, agent_fault, agent_faults, database, record (None before the first call), calls
            (oldest first), hops (the intent monitor's record, oldest first) and record_error (None: the record was
            read).
        :raises json.JSONDecodeError: If the record was read while the middleware was writing it; ask again.
        """
        graph: ProvenanceGraph | None = ProvenanceGraph.load(self.record_path) if self.record_path.exists() else None
        return {
            **self.surroundings(),
            "record": self.record(graph) if graph else None,
            "calls": self.calls(graph) if graph else [],
            "hops": self.hops(graph) if graph else [],
            "record_error": None,
        }

    def unreadable(self, reason: str) -> dict[str, Any]:
        """
        :param reason: Why the record could not be read.
        :return: The same keys as build(), without the record, so the page still shows the database and its controls.
        """
        return {**self.surroundings(), "record": None, "calls": [], "hops": [], "record_error": reason}

    @staticmethod
    def surroundings() -> dict[str, Any]:
        """:return: What the page shows besides the record: the two fault switches and the HR database."""
        return {
            "fault": FaultSwitch.current(),
            "faults": [{"name": name, "description": text} for name, text in FaultSwitch.DESCRIPTIONS.items()],
            "agent_fault": AgentFaultSwitch.current(),
            "agent_faults": [
                {"name": name, "description": text} for name, text in AgentFaultSwitch.DESCRIPTIONS.items()
            ],
            "database": HrDatabaseView.read(),
        }

    def record(self, graph: ProvenanceGraph) -> dict[str, Any]:
        """
        :return: The record as saved, without checking it: integrity is checked only on request (RecordCheck), and
            the fingerprint lets the page tell whether its last check still applies.
        """
        return {
            "run_id": graph.run_id,
            "fingerprint": RecordCheck.fingerprint(self.record_path),
            "head": graph.head(),
            "anchor": AnchorLog.latest(graph.run_id),
            "anchor_log": str(AnchorLog.PATH),
            "pending": len(graph.pending()),
            "nodes": [self.node(index, node) for index, node in enumerate(graph.nodes)],
        }

    def node(self, index: int, node: dict[str, Any]) -> dict[str, Any]:
        """:return: One node as the page lists it, unchecked."""
        malformed: list[str] = self.shape_problems(node)
        return {
            "index": index,
            "kind": node.get("kind"),
            "time": node.get("time"),
            "hash": node.get("hash"),
            "prev": node.get("prev"),
            "parents": node.get("parents", []),
            "label": f"malformed: {'; '.join(malformed)}" if malformed else self.label(node),
            "malformed": malformed,
            "data": node.get("data", {}),  # for the page's node editor, as it is on disk, so it can be put right
        }

    @classmethod
    def shape_problems(cls, node: dict[str, Any]) -> list[str]:
        """:return: Each part of the node's data the page cannot read, in plain words ("args is null, ...")."""
        data: Any = node.get("data", {})
        if not isinstance(data, dict):
            return [f"data is {cls.json_type(data)}, expected an object"]
        expected: dict[str, type] = cls.SHAPES.get(node.get("kind"), {})
        return [
            f"{field} is {cls.json_type(data.get(field))}, expected {cls.JSON_TYPES.get(kind)}"
            for field, kind in expected.items()
            if field in data and not isinstance(data.get(field), kind)
        ]

    @classmethod
    def readable_data(cls, node: dict[str, Any]) -> dict[str, Any]:
        """:return: The node's data without the fields shape_problems() reports, so the rest can still be read."""
        data: Any = node.get("data", {})
        if not isinstance(data, dict):
            return {}
        expected: dict[str, type] = cls.SHAPES.get(node.get("kind"), {})
        return {
            field: value
            for field, value in data.items()
            if field not in expected or isinstance(value, expected.get(field))
        }

    @classmethod
    def json_type(cls, value: Any) -> str:
        """:return: What the value is, in JSON's words ("null", "a list")."""
        return cls.JSON_TYPES.get(type(value), type(value).__name__)

    @classmethod
    def label(cls, node: dict[str, Any]) -> str:
        """:return: One short line saying what the node holds."""
        data: dict[str, Any] = cls.readable_data(node)
        args: dict[str, Any] = data.get("args", {})
        labels: dict[str, str] = {
            "run": "session started",
            "user": f"employee {data.get('user')}",
            "operation": f"operation {data.get('operation')}",
            "tool_call": f"asked {args.get('employee_id')} {args.get('start_date')} to {args.get('end_date')}",
            "tool_reply": f"tool said {str(data.get('reply'))[:70]}",
            "verification": f"verdict {data.get('verdict')}",
            "intent_confirmed": f"confirmed {len(data.get('requests', []))} request(s)",
            "hop_check": f"{data.get('agent')} -> {data.get('callee') or 'end of turn'}: {data.get('label')}",
        }
        return labels.get(node.get("kind"), node.get("kind", ""))

    @staticmethod
    def hops(graph: ProvenanceGraph) -> list[dict[str, Any]]:
        """
        :return: The intent monitor's record, oldest first (IntentMonitorMiddleware): each turn's confirmed
            requests, and each hop's label with the dates found and expected.
        """
        entries: list[dict[str, Any]] = []
        for node in graph.nodes:
            data: dict[str, Any] = node.get("data", {})
            if node.get("kind") == "intent_confirmed":
                entries.append({"kind": "confirmed", "time": node.get("time"), "requests": data.get("requests", [])})
            elif node.get("kind") == "hop_check":
                entries.append(
                    {
                        "kind": "hop",
                        "time": node.get("time"),
                        "hash": node.get("hash"),
                        "agent": data.get("agent"),
                        "callee": data.get("callee"),
                        "booking": data.get("booking"),
                        "mode": data.get("mode"),
                        "label": data.get("label"),
                        "found": data.get("found", []),
                        "expected": data.get("expected", []),
                        "unmatched": data.get("unmatched", []),
                    }
                )
        return entries

    def calls(self, graph: ProvenanceGraph) -> list[dict[str, Any]]:
        """:return: One entry per verification: its steps, what was asked, said and written, and the verdicts."""
        by_hash: dict[str, dict[str, Any]] = {node.get("hash"): node for node in graph.nodes}
        replies: dict[str, dict[str, Any]] = {
            self.readable_data(node).get("idempotency_key"): node
            for node in graph.nodes
            if node.get("kind") == "tool_reply"
        }
        anchored: set[str] = self.anchored_heads(graph.run_id)
        verifications: list[dict[str, Any]] = [node for node in graph.nodes if node.get("kind") == "verification"]
        return [
            self.call(number, verification, by_hash, replies, anchored)
            for number, verification in enumerate(verifications, start=1)
        ]

    @classmethod
    def call(
        cls,
        number: int,
        verification: dict[str, Any],
        by_hash: dict[str, dict[str, Any]],
        replies: dict[str, dict[str, Any]],
        anchored: set[str],
    ) -> dict[str, Any]:
        """:return: The page's view of one verified call."""
        data: dict[str, Any] = cls.readable_data(verification)
        key: str = data.get("idempotency_key", "")
        # A verification's last parent is the tool_call it checked (see ProvenanceMiddleware step 7).
        parents: list[str] = verification.get("parents", [])
        call: dict[str, Any] = by_hash.get(parents[-1], {}) if parents else {}
        reply_node: dict[str, Any] = replies.get(key, {})
        args: dict[str, Any] = cls.readable_data(call).get("args", {})
        reply: str = str(cls.readable_data(reply_node).get("reply", ""))
        rows: list[dict[str, Any]] = data.get("rows", [])
        # Every part of this call the page cannot read, named by the node it is in.
        damaged: list[str] = [
            f"{node.get('kind')}: {problem}"
            for node in (call, reply_node, verification)
            for problem in cls.shape_problems(node)
        ]
        return {
            **cls.recheck(key, args, reply, damaged),
            "query": HrDatabaseView.VERIFIER_QUERY.replace("?", f"'{key}'"),
            "overlapping": data.get("overlapping", []),
            "number": number,
            "time": verification.get("time"),
            "hash": verification.get("hash"),
            "key": key,
            # The request as the tool and the verifier read it (a missing end date is the start date), so the page
            # compares the database against what was checked, as the terminal verifier does.
            "asked": SchedulePto.normalize(args),
            "reply": reply,
            "rows": rows,
            "verdict": data.get("verdict"),
            "problems": data.get("problems", []),
            "damaged": damaged,
            "steps": [
                {"name": "Tagged", "detail": f"hidden key {key[:8]}", "done": bool(key)},
                {"name": "Recorded request", "detail": f"node {str(call.get('hash'))[:8]}", "done": bool(call)},
                {"name": "Ran tool", "detail": "tool replied", "done": bool(reply_node)},
                {
                    "name": "Recorded reply",
                    "detail": f"node {str(reply_node.get('hash'))[:8]}",
                    "done": bool(reply_node),
                },
                {"name": "Checked HR database", "detail": f"{len(rows)} row(s) under the key", "done": True},
                {
                    "name": "Anchored",
                    "detail": f"head {str(verification.get('hash'))[:8]} in the anchor log",
                    "done": verification.get("hash") in anchored,
                },
            ],
        }

    @staticmethod
    def recheck(key: str, args: dict[str, Any], reply: str, damaged: list[str]) -> dict[str, Any]:
        """
        Independent re-check: look the key up in the database again now, and judge the call again. Skipped when part
        of the call is unreadable: judging what is left would give a verdict about a request nobody made.

        :return: rows_now (rows under the key now) and recheck (verdict and problems).
        """
        rows_now: list[dict[str, Any]] = HrDatabase.requests_with_key(key)
        result: dict[str, Any] = (
            {"verdict": "unreadable", "problems": damaged}
            if damaged
            else PtoVerifier.check(args, reply, rows_now, HrDatabase.overlapping_requests(rows_now, key))
        )
        return {
            "rows_now": len(rows_now),
            "recheck": {"verdict": result.get("verdict"), "problems": result.get("problems")},
        }

    @staticmethod
    def anchored_heads(run_id: str) -> set[str]:
        """:return: Every head the anchor log holds for this session."""
        if not AnchorLog.PATH.exists():
            return set()
        lines: list[str] = AnchorLog.PATH.read_text(encoding="utf-8").splitlines()
        entries: list[dict[str, Any]] = [json.loads(line) for line in lines if line.strip()]
        return {entry.get("head") for entry in entries if entry.get("run_id") == run_id}
