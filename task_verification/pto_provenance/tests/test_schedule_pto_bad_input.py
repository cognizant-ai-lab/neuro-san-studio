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
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from task_verification.pto_provenance.coded_tools.schedule_pto import SchedulePto
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.idempotency_context import IdempotencyContext
from task_verification.pto_provenance.pto_verifier import PtoVerifier


class TestSchedulePtoBadInput:
    """How the schedule tool handles input it should not accept as given: no key, unknown or messy ids, bad faults."""

    GOOD_ARGS: dict[str, str] = {"employee_id": "E-1042", "start_date": "2026-12-03", "end_date": "2026-12-03"}

    @pytest.fixture(autouse=True)
    def temporary_database(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: point the database at a throwaway file, create its tables, no fault switched on."""
        monkeypatch.setattr(HrDatabase, "PATH", tmp_path / "hr.db")
        monkeypatch.delenv("PTO_FAULT", raising=False)
        HrDatabase.reset()

    @staticmethod
    def schedule(args: dict[str, str], key: str | None = "test-key-1") -> Any:
        """Call the tool with these arguments, under the given idempotency key (None = no key set)."""
        token = IdempotencyContext.KEY.set(key)
        try:
            return asyncio.run(SchedulePto().async_invoke(args, {}))
        finally:
            IdempotencyContext.KEY.reset(token)

    @staticmethod
    def count_requests() -> int:
        """:return: How many PTO requests the database holds in total, whatever their key."""
        with closing(sqlite3.connect(HrDatabase.PATH)) as db:
            return db.execute("SELECT COUNT(*) FROM pto_requests").fetchone()[0]

    def test_refuses_to_run_without_a_key(self) -> None:
        """No idempotency key: the tool raises instead of writing a row nothing could trace back to a call."""
        with pytest.raises(ValueError, match="No idempotency key"):
            self.schedule(self.GOOD_ARGS, key=None)
        assert self.count_requests() == 0

    def test_unknown_employee_gets_an_honest_error(self) -> None:
        """E-9999 is not in the employees table: the tool tells the agent so, and nothing is written."""
        reply = self.schedule({**self.GOOD_ARGS, "employee_id": "E-9999"})
        assert reply == "Error: unknown employee 'E-9999', request not submitted."
        assert self.count_requests() == 0

    def test_messy_employee_id_is_normalized(self) -> None:
        """Stray spaces and lower case (" e-1042 ") are cleaned to E-1042 before writing, so the row is correct."""
        reply = self.schedule({**self.GOOD_ARGS, "employee_id": " e-1042 ", "start_date": " 2026-12-03"})
        assert reply.get("employee_id") == "E-1042"
        assert HrDatabase.requests_with_key("test-key-1")[0].get("employee_id") == "E-1042"
        assert HrDatabase.requests_with_key("test-key-1")[0].get("start_date") == "2026-12-03"

    def test_misspelled_fault_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A misspelled fault ("nowrite") is rejected with an error instead of silently running with no fault."""
        monkeypatch.setenv("PTO_FAULT", "nowrite")
        with pytest.raises(ValueError, match="Unknown PTO_FAULT 'nowrite'"):
            self.schedule(self.GOOD_ARGS)
        assert self.count_requests() == 0

    @pytest.mark.parametrize(
        ("start_date", "end_date", "problem"),
        [
            ("2026-12-3", "2026-12-03", "start_date '2026-12-3' is not a YYYY-MM-DD date"),  # sorts after Dec 10
            ("Dec 3 2026", "2026-12-03", "start_date 'Dec 3 2026' is not a YYYY-MM-DD date"),
            ("20261203", "2026-12-03", "start_date '20261203' is not a YYYY-MM-DD date"),  # fromisoformat takes it
            ("2026-12-03", "2026-12-5", "end_date '2026-12-5' is not a YYYY-MM-DD date"),
        ],
    )
    def test_a_wrongly_written_date_tells_the_agent_to_call_again(
        self, start_date: str, end_date: str, problem: str
    ) -> None:
        """The agent knows the date but wrote it wrongly: the error asks for YYYY-MM-DD. Nothing is written."""
        reply = self.schedule({**self.GOOD_ARGS, "start_date": start_date, "end_date": end_date})
        assert reply == f"Error: {problem}. {SchedulePto.REFORMAT}"
        assert self.count_requests() == 0

    @pytest.mark.parametrize(
        ("start_date", "end_date", "problem"),
        [
            ("2026-02-30", "2026-02-30", "start_date '2026-02-30' is not a real date"),
            ("2026-12-10", "2026-12-03", "start_date 2026-12-10 is after end_date 2026-12-03"),
        ],
    )
    def test_unclear_dates_tell_the_agent_to_ask_the_employee(
        self, start_date: str, end_date: str, problem: str
    ) -> None:
        """No such day, or a start after the end: the intended dates are unclear, so the agent must ask, not guess."""
        reply = self.schedule({**self.GOOD_ARGS, "start_date": start_date, "end_date": end_date})
        assert reply == f"Error: {problem}. {SchedulePto.ASK_EMPLOYEE}"
        assert self.count_requests() == 0

    def test_a_refused_date_is_an_honest_failure(self) -> None:
        """The verifier grades a refused date as failure_confirmed: the tool said it failed and wrote nothing."""
        args: dict[str, str] = {**self.GOOD_ARGS, "start_date": "2026-12-3"}
        reply = self.schedule(args)
        assert PtoVerifier.check(args, reply, HrDatabase.requests_with_key("test-key-1")).get("verdict") == (
            "failure_confirmed"
        )

    @pytest.mark.parametrize("end_date", ["absent", None, ""])
    def test_missing_end_date_books_a_single_day_and_verifies(self, end_date: str | None) -> None:
        """No end date (left out, null or empty) means a single day, and the verifier agrees: verified."""
        args: dict[str, Any] = {"employee_id": "E-1042", "start_date": "2026-12-03"}
        if end_date != "absent":
            args["end_date"] = end_date
        reply = self.schedule(args)
        rows: list[dict[str, Any]] = HrDatabase.requests_with_key("test-key-1")
        assert rows[0].get("end_date") == "2026-12-03"
        assert PtoVerifier.check(args, str(reply), rows).get("verdict") == "verified"
