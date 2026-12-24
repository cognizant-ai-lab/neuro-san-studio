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

import pytest
from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph
from task_verification.pto_provenance.provenance_middleware import ProvenanceMiddleware
from task_verification.pto_provenance.verifier_console import VerifierConsole


class TestVerifierConsole:
    """
    The terminal verifier's refresh. It redraws only when what it watches changes, so damage to the record or the
    anchor log must change what it watches, or the old "intact" stays on screen.
    """

    @pytest.fixture(autouse=True)
    def fresh_session(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: throwaway database, fault file, anchor log and record, holding one saved call."""
        monkeypatch.setattr(HrDatabase, "PATH", tmp_path / "hr.db")  # the fault file sits next to it
        monkeypatch.setattr(AnchorLog, "PATH", tmp_path / "anchors.jsonl")
        monkeypatch.setattr(ProvenanceMiddleware, "LIVE_RECORD", tmp_path / "live_record.json")
        monkeypatch.delenv("PTO_FAULT", raising=False)
        HrDatabase.reset()
        graph: ProvenanceGraph = ProvenanceGraph.reset()
        graph.extend("E-1042", "ScheduleLeaveAPI", "tool_call", {"args": {"start_date": "2026-12-03"}})
        ProvenanceMiddleware.persist(graph)

    @staticmethod
    def delete_anchor_log() -> None:
        """Damage: the anchor log is gone."""
        AnchorLog.PATH.unlink()

    @staticmethod
    def break_record() -> None:
        """Damage: the saved record is no longer JSON."""
        ProvenanceMiddleware.LIVE_RECORD.write_text("{", encoding="utf-8")

    @staticmethod
    def edit_record() -> None:
        """Damage: a node's content is changed, and every stored hash is left as it was."""
        record: dict[str, Any] = json.loads(ProvenanceMiddleware.LIVE_RECORD.read_text(encoding="utf-8"))
        record.get("nodes")[-1].get("data").get("args")["start_date"] = "2026-12-04"
        ProvenanceMiddleware.LIVE_RECORD.write_text(json.dumps(record), encoding="utf-8")

    @pytest.mark.parametrize(
        "damage, shown",
        [
            ("delete_anchor_log", "NO ANCHOR"),
            ("break_record", "RECORD UNREADABLE"),
            ("edit_record", "TAMPERED"),
        ],
    )
    def test_refresh_redraws_when_the_record_loses_its_check(
        self, damage: str, shown: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The screen says intact; after the damage, the next refresh must redraw and say what is wrong."""
        console = VerifierConsole()
        console.refresh()
        assert "intact against the anchor" in capsys.readouterr().out

        getattr(self, damage)()
        console.refresh()
        assert shown in capsys.readouterr().out, damage

    def test_refresh_does_not_redraw_when_nothing_changed(self, capsys: pytest.CaptureFixture[str]) -> None:
        """No change, no redraw: the screen is not cleared and drawn again every half second."""
        console = VerifierConsole()
        console.refresh()
        capsys.readouterr()

        console.refresh()
        assert capsys.readouterr().out == ""
