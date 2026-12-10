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

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph


class TestProvenanceGraph:
    """
    The graph's structure, its pending list, and which tampering it detects. The test session's nodes, by position:
      0 run, 1 user, 2 operation, 3 tool_call, 4 tool_reply, 5 verification
    """

    @staticmethod
    def one_verified_call() -> ProvenanceGraph:
        """:return: A graph holding one tool call, its reply and its verification, for E-1042."""
        graph = ProvenanceGraph()
        call = graph.extend("E-1042", "ScheduleLeaveAPI", "tool_call", {"args": {"start_date": "2026-12-03"}})
        graph.extend("E-1042", "ScheduleLeaveAPI", "tool_reply", {"reply": "submitted"})
        graph.extend("E-1042", "ScheduleLeaveAPI", "verification", {"verdict": "verified"}, also=[call])
        return graph

    def test_structure(self) -> None:
        """Branch links via parents, one timeline via prev, the verification points back at its call."""
        graph = self.one_verified_call()
        nodes = graph.nodes
        kinds = [n.get("kind") for n in nodes]
        assert kinds == ["run", "user", "operation", "tool_call", "tool_reply", "verification"]
        assert all(nodes[i].get("prev") == nodes[i - 1].get("hash") for i in range(1, len(nodes)))
        assert nodes[5].get("parents") == [nodes[4].get("hash"), nodes[3].get("hash")]
        assert graph.heads.get("E-1042/ScheduleLeaveAPI") == graph.head()

    def test_pending_lists_calls_not_yet_verified(self) -> None:
        """A call is pending until a verification points to it."""
        graph = ProvenanceGraph()
        call = graph.extend("E-1042", "ScheduleLeaveAPI", "tool_call", {"args": {}})
        assert graph.pending() == [call]
        graph.extend("E-1042", "ScheduleLeaveAPI", "verification", {"verdict": "verified"}, also=[call])
        assert graph.pending() == []

    def test_a_verification_checks_only_its_own_call(self) -> None:
        """
        Two calls for the same employee overlap: B's call lands before A's verification, so it becomes that
        verification's branch parent. B must stay pending: only the call a verification names is checked.
        """
        graph = ProvenanceGraph()
        call_a = graph.extend("E-1042", "ScheduleLeaveAPI", "tool_call", {"args": {}})
        call_b = graph.extend("E-1042", "ScheduleLeaveAPI", "tool_call", {"args": {}})
        graph.extend("E-1042", "ScheduleLeaveAPI", "verification", {"verdict": "verified"}, also=[call_a])
        assert graph.pending() == [call_b]

    def test_untouched_graph_is_intact(self) -> None:
        """No tampering: intact, with and without the anchor."""
        graph = self.one_verified_call()
        assert graph.chain_intact()
        assert graph.intact(anchor=graph.head())

    def test_edited_value_is_detected(self) -> None:
        """Flipping a recorded verdict changes the node, so its hash no longer matches."""
        graph = self.one_verified_call()
        graph.nodes[5]["data"]["verdict"] = "not_verified"
        assert not graph.chain_intact()

    def test_added_space_is_detected(self) -> None:
        """Even one added space in a recorded value changes the hash: the encoding never cleans values."""
        graph = self.one_verified_call()
        graph.nodes[3]["data"]["args"]["start_date"] = "2026-12-03 "
        assert not graph.chain_intact()

    def test_deleted_middle_node_is_detected(self) -> None:
        """The node after the gap still names the deleted node as its prev."""
        graph = self.one_verified_call()
        del graph.nodes[4]
        assert not graph.chain_intact()

    def test_deleted_newest_node_needs_the_anchor(self) -> None:
        """Nothing comes after the newest node, so deleting it breaks no link; only the anchor reveals it."""
        graph = self.one_verified_call()
        anchor = graph.head()
        del graph.nodes[-1]
        assert graph.chain_intact()
        assert not graph.intact(anchor=anchor)

    def test_intact_requires_an_anchor(self) -> None:
        """Without an anchor, intact() raises instead of quietly checking the chain alone."""
        graph = self.one_verified_call()
        with pytest.raises(ValueError):
            graph.intact(anchor=None)

    def test_threads_adding_at_once_keep_the_chain_intact(self) -> None:
        """
        Sessions on different threads share one graph. Each node must still link to the node written just before
        it, with every node kept and each branch started once.
        """
        # Python switches threads only every few milliseconds, long enough for each extend() to finish first, which
        # would hide the race and let this test pass without the lock. Switching every microsecond makes the threads
        # interleave inside extend(), as slower real calls do.
        normal_interval: float = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            graph = ProvenanceGraph()
            with ThreadPoolExecutor(max_workers=8) as pool:
                for result in [pool.submit(self.add_call, graph, number) for number in range(200)]:
                    result.result()  # re-raises anything a thread raised
        finally:
            sys.setswitchinterval(normal_interval)
        assert graph.chain_intact()
        users: list[str] = [n.get("data").get("user") for n in graph.nodes if n.get("kind") == "user"]
        assert sorted(users) == ["E-0", "E-1", "E-2", "E-3"]  # each branch started once, not once per thread
        assert len(graph.nodes) == 1 + 4 * 2 + 200  # the run, a user and an operation per employee, every call

    @staticmethod
    def add_call(graph: ProvenanceGraph, number: int) -> None:
        """One thread's tool call, on one of four employees' branches."""
        graph.extend(f"E-{number % 4}", "ScheduleLeaveAPI", "tool_call", {"number": number})

    def test_save_writes_the_whole_graph_and_no_temporary_file(self, tmp_path: Path) -> None:
        """save() writes through a temporary file and renames it: the graph loads back whole, nothing is left over."""
        graph = self.one_verified_call()
        graph.save(tmp_path / "record.json")
        assert ProvenanceGraph.load(tmp_path / "record.json").intact(anchor=graph.head())
        assert [path.name for path in tmp_path.iterdir()] == ["record.json"]
