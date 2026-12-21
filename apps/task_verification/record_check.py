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

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any

from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph


class RecordCheck:
    """
    The record's integrity check, run only when the presenter clicks Check Session: nothing checks the record on its
    own, so a forgery goes unnoticed until someone looks. This is the pattern a deployment would use (check before
    relying on a record), rather than the page polling it.

    Two checks, kept apart so the page can show which one caught a forgery:
      chain   every hash matches its node and every link points backwards (ProvenanceGraph.chain_intact())
      anchor  the record still ends at the hash last written to the anchor log
    The result carries the fingerprint (sha256) of the file it checked. The page shows the result only while the
    saved record still has that fingerprint, so any change (a booking, a tamper, a restore) makes it "not checked".
    """

    def __init__(self, record_path: Path) -> None:
        """:param record_path: The graph the middleware saves after every verification."""
        self.record_path: Path = record_path

    @staticmethod
    def fingerprint(record_path: Path) -> str | None:
        """:return: sha256 of the saved record's bytes, or None if there is no record."""
        if not record_path.exists():
            return None
        return hashlib.sha256(record_path.read_bytes()).hexdigest()

    def run(self) -> dict[str, Any]:
        """
        :return: fingerprint, checked_at, chain_intact, ends_at_anchor, intact, head, anchor, and broken (the nodes
            with problems: index, kind and what is wrong).
        :raises FileNotFoundError: If there is no record yet.
        :raises json.JSONDecodeError: If the record was read while the middleware was writing it; ask again.
        """
        if not self.record_path.exists():
            raise FileNotFoundError(f"No record to check yet at {self.record_path}")
        # Fingerprint first, then load: if the file changes in between, the result names the older file, so the page
        # shows "not checked" rather than a result for contents it did not check.
        fingerprint: str | None = self.fingerprint(self.record_path)
        graph: ProvenanceGraph = ProvenanceGraph.load(self.record_path)
        anchor: str | None = AnchorLog.latest(graph.run_id)
        return {
            "fingerprint": fingerprint,
            "checked_at": datetime.now().isoformat(timespec="seconds"),
            "head": graph.head(),
            "anchor": anchor,
            "chain_intact": graph.chain_intact(),
            "ends_at_anchor": anchor is not None and graph.head() == anchor,  # nothing rewritten or cut at the end
            "intact": anchor is not None and graph.intact(anchor=anchor),  # no anchor: the record cannot be confirmed
            "broken": self.broken_nodes(graph),
        }

    @staticmethod
    def broken_nodes(graph: ProvenanceGraph) -> list[dict[str, Any]]:
        """
        The same walk as ProvenanceGraph.chain_intact(), but it names each broken node instead of stopping at one.

        Each node's prev is compared with the stored hash of the node before it, so an edited node shows up alone:
        its contents no longer match its hash, while the links after it still name that (now wrong) hash.

        :return: Per broken node: index, kind, problems (short labels) and evidence: for each problem, the values the
            check compared, as [label, hash] rows (two rows for a mismatch, one for a parent that does not exist).
        """
        seen: set[str] = set()
        prev: str | None = None
        broken: list[dict[str, Any]] = []
        for index, node in enumerate(graph.nodes):
            evidence: list[dict[str, Any]] = []
            recomputed: str = ProvenanceGraph.digest(node)
            if node.get("hash") != recomputed:
                evidence.append(
                    {"problem": "edited", "rows": [["stored", node.get("hash")], ["recomputed", recomputed]]}
                )
            if node.get("prev") != prev:
                evidence.append(
                    {"problem": "prev link broken", "rows": [["prev", node.get("prev")], ["node before", prev]]}
                )
            for parent in node.get("parents", []):
                if parent not in seen:
                    evidence.append({"problem": "parent link broken", "rows": [["no earlier node", parent]]})
            if evidence:
                problems: list[str] = list(dict.fromkeys(item.get("problem") for item in evidence))  # unique, in order
                broken.append({"index": index, "kind": node.get("kind"), "problems": problems, "evidence": evidence})
            prev = node.get("hash")
            seen.add(prev)
        return broken
