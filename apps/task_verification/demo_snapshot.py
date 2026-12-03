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
    """

    def __init__(self, record_path: Path) -> None:
        """:param record_path: The graph the middleware saves after every verification."""
        self.record_path: Path = record_path

    def build(self) -> dict[str, Any]:
        """
        :return: fault, faults, agent_fault, agent_faults, record (None before the first call) and calls (oldest
            first).
        :raises json.JSONDecodeError: If the record was read while the middleware was writing it; ask again.
        """
        graph: ProvenanceGraph | None = ProvenanceGraph.load(self.record_path) if self.record_path.exists() else None
        return {
            "fault": FaultSwitch.current(),
            "faults": [{"name": name, "description": text} for name, text in FaultSwitch.DESCRIPTIONS.items()],
            "agent_fault": AgentFaultSwitch.current(),
            "agent_faults": [
                {"name": name, "description": text} for name, text in AgentFaultSwitch.DESCRIPTIONS.items()
            ],
            "database": HrDatabaseView.read(),
            "record": self.record(graph) if graph else None,
            "calls": self.calls(graph) if graph else [],
            "hops": self.hops(graph) if graph else [],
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
        return {
            "index": index,
            "kind": node.get("kind"),
            "time": node.get("time"),
            "hash": node.get("hash"),
            "prev": node.get("prev"),
            "parents": node.get("parents", []),
            "label": self.label(node),
            "data": node.get("data", {}),  # for the page's node editor
        }

    @staticmethod
    def label(node: dict[str, Any]) -> str:
        """:return: One short line saying what the node holds."""
        data: dict[str, Any] = node.get("data", {})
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
            node.get("data", {}).get("idempotency_key"): node
            for node in graph.nodes
            if node.get("kind") == "tool_reply"
        }
        anchored: set[str] = self.anchored_heads(graph.run_id)
        verifications: list[dict[str, Any]] = [node for node in graph.nodes if node.get("kind") == "verification"]
        return [
            self.call(number, verification, by_hash, replies, anchored)
            for number, verification in enumerate(verifications, start=1)
        ]

    @staticmethod
    def call(
        number: int,
        verification: dict[str, Any],
        by_hash: dict[str, dict[str, Any]],
        replies: dict[str, dict[str, Any]],
        anchored: set[str],
    ) -> dict[str, Any]:
        """:return: The page's view of one verified call."""
        data: dict[str, Any] = verification.get("data", {})
        key: str = data.get("idempotency_key", "")
        # A verification's last parent is the tool_call it checked (see ProvenanceMiddleware step 7).
        parents: list[str] = verification.get("parents", [])
        call: dict[str, Any] = by_hash.get(parents[-1], {}) if parents else {}
        reply_node: dict[str, Any] = replies.get(key, {})
        args: dict[str, Any] = call.get("data", {}).get("args", {})
        reply: str = str(reply_node.get("data", {}).get("reply", ""))
        rows: list[dict[str, Any]] = data.get("rows", [])
        # Independent re-check: look the key up in the database again now, and judge it again.
        rows_now: list[dict[str, Any]] = HrDatabase.requests_with_key(key)
        recheck: dict[str, Any] = PtoVerifier.check(
            args, reply, rows_now, HrDatabase.overlapping_requests(rows_now, key)
        )
        return {
            "query": HrDatabaseView.VERIFIER_QUERY.replace("?", f"'{key}'"),
            "rows_now": len(rows_now),
            "overlapping": data.get("overlapping", []),
            "number": number,
            "time": verification.get("time"),
            "hash": verification.get("hash"),
            "key": key,
            "asked": args,
            "reply": reply,
            "rows": rows,
            "verdict": data.get("verdict"),
            "problems": data.get("problems", []),
            "recheck": {"verdict": recheck.get("verdict"), "problems": recheck.get("problems")},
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
    def anchored_heads(run_id: str) -> set[str]:
        """:return: Every head the anchor log holds for this session."""
        if not AnchorLog.PATH.exists():
            return set()
        lines: list[str] = AnchorLog.PATH.read_text(encoding="utf-8").splitlines()
        entries: list[dict[str, Any]] = [json.loads(line) for line in lines if line.strip()]
        return {entry.get("head") for entry in entries if entry.get("run_id") == run_id}
