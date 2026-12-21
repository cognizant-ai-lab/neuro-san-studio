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
import json
from pathlib import Path
from typing import Any

from task_verification.pto_provenance.provenance_graph import ProvenanceGraph


class RecordTamperer:
    """
    Demo only: forges the saved record the way an insider might, to show which check catches each forgery.

    Two kinds of forgery:
      tamper()  one-click shortcut: cover up the newest failed check by rewriting its verdict to "verified". It
                starts again from the genuine record each time, so "edit" then "rewrite" shows both checks in turn.
      edit()    the presenter's own edit: replace any node's contents. Edits stack on what is on disk, so several
                nodes can be changed one after another.
    Each in two modes:
      edit     hashes left alone. The hash chain catches it: that node's contents no longer match its hash.
      rewrite  then every later hash, prev link and parent link is recomputed, so the chain is consistent again and
               ProvenanceGraph.intact() passes. The anchor catches it: the record no longer ends at the hash the
               anchor log holds.
    The genuine record is kept in a backup file, so restore() can put it back. The agent server rewrites the record
    from its memory after its next call, which also undoes a forgery; the backup is then stale and is dropped.
    It never touches the HR database, the anchor log or the server's in-memory graph.
    """

    MODES: tuple[str, ...] = ("edit", "rewrite")

    def __init__(self, record_path: Path) -> None:
        """:param record_path: The graph the middleware saves after every verification."""
        self.record_path: Path = record_path
        self.backup_path: Path = record_path.with_name(f"{record_path.stem}.genuine.json")

    def tamper(self, mode: str) -> str:
        """
        Forge the record on disk. A second forgery starts again from the genuine record, not from the first forgery.

        :param mode: "edit" or "rewrite".
        :return: The hash of the forged verification node, as it now appears in the file.
        :raises ValueError: For an unknown mode.
        :raises FileNotFoundError: If no record has been saved yet.
        :raises LookupError: If the record holds no failed check to cover up.
        """
        if mode not in self.MODES:
            raise ValueError(f"Unknown tamper mode {mode!r}; expected one of {self.MODES}.")
        genuine: str = self.genuine_text()
        record: dict[str, Any] = json.loads(genuine)
        nodes: list[dict[str, Any]] = record.get("nodes", [])
        failed: list[int] = [
            index
            for index, node in enumerate(nodes)
            if node.get("kind") == "verification" and node.get("data", {}).get("verdict") == "not_verified"
        ]
        if not failed:
            raise LookupError("No failed check to hide.")
        target: int = failed[-1]
        nodes[target]["data"] = {**nodes[target].get("data", {}), "verdict": "verified", "problems": []}
        if mode == "rewrite":
            self.rehash(record, target)
        self.write_forgery(genuine, record)
        return nodes[target].get("hash")

    def edit(self, index: int, expected_hash: str, data: dict[str, Any], mode: str) -> str:
        """
        Replace one node's contents (its data) in the record on disk, on top of any earlier forgery.

        :param index: The node's position in the record.
        :param expected_hash: The hash the page showed for that node, so an edit never lands on a node that changed
            since the page drew it (a new booking, a reset, an earlier edit that recomputed the hashes).
        :param data: The node's new contents.
        :param mode: "edit" (keep every hash) or "rewrite" (recompute the hashes from this node on).
        :return: The node's hash as it now appears in the file.
        :raises ValueError: For an unknown mode, or contents that are not a JSON object.
        :raises FileNotFoundError: If no record has been saved yet.
        :raises LookupError: If there is no such node, or it is no longer the node the page showed.
        """
        if mode not in self.MODES:
            raise ValueError(f"Unknown tamper mode {mode!r}; expected one of {self.MODES}.")
        if not isinstance(data, dict):
            raise ValueError("Contents must be a JSON object.")
        genuine: str = self.genuine_text()
        record: dict[str, Any] = json.loads(self.record_path.read_text(encoding="utf-8"))
        nodes: list[dict[str, Any]] = record.get("nodes", [])
        if not 0 <= index < len(nodes) or nodes[index].get("hash") != expected_hash:
            raise LookupError("Node changed. Select it again.")
        nodes[index]["data"] = data
        if mode == "rewrite":
            self.rehash(record, index)
        self.write_forgery(genuine, record)
        return nodes[index].get("hash")

    def write_forgery(self, genuine: str, record: dict[str, Any]) -> None:
        """Write the forged record, and a backup holding the genuine text and the forgery's sha256."""
        forged: str = json.dumps(record, indent=2, default=str)
        self.backup_path.write_text(
            json.dumps({"genuine": genuine, "forged_sha256": self.sha256(forged)}), encoding="utf-8"
        )
        self.record_path.write_text(forged, encoding="utf-8")

    def restore(self) -> bool:
        """:return: True if a forgery was on disk and the genuine record is back; False if there was none."""
        restored: bool = self.is_forged()
        if restored:
            self.record_path.write_text(self.backup().get("genuine"), encoding="utf-8")
        self.backup_path.unlink(missing_ok=True)
        return restored

    def is_forged(self) -> bool:
        """:return: True if the record on disk is still the forgery written by tamper()."""
        if not self.backup_path.exists() or not self.record_path.exists():
            return False
        return self.sha256(self.record_path.read_text(encoding="utf-8")) == self.backup().get("forged_sha256")

    def genuine_text(self) -> str:
        """:return: The genuine record: the backup while a forgery is on disk, otherwise the file itself."""
        if self.is_forged():
            return self.backup().get("genuine")
        return self.record_path.read_text(encoding="utf-8")

    def backup(self) -> dict[str, Any]:
        """:return: The backup file: the genuine record's text and the forged file's sha256."""
        return json.loads(self.backup_path.read_text(encoding="utf-8"))

    @staticmethod
    def rehash(record: dict[str, Any], start: int) -> None:
        """
        Recompute the hash of every node from start on, carrying each new hash into the later links that named it,
        and into the saved head and branch heads. This is what a careful forger does to make the chain check pass.
        """
        renamed: dict[str, str] = {}  # old hash -> new hash
        for node in record.get("nodes", [])[start:]:
            node["prev"] = renamed.get(node.get("prev"), node.get("prev"))
            node["parents"] = [renamed.get(parent, parent) for parent in node.get("parents", [])]
            old: str = node.get("hash")
            node["hash"] = ProvenanceGraph.digest(node)
            renamed[old] = node.get("hash")
        record["head"] = renamed.get(record.get("head"), record.get("head"))
        record["heads"] = {branch: renamed.get(head, head) for branch, head in record.get("heads", {}).items()}

    @staticmethod
    def sha256(text: str) -> str:
        """:return: The sha256 of the text, to recognize the forged file later."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
