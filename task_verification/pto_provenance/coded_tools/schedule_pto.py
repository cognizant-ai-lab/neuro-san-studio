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
import re
import sqlite3
from datetime import date
from typing import Any

from neuro_san.interfaces.coded_tool import CodedTool
from task_verification.pto_provenance.fault_switch import FaultSwitch
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.idempotency_context import IdempotencyContext


class SchedulePto(CodedTool):
    """
    Schedules PTO: writes one row to the HR database, tagged with the idempotency key from the middleware.

    FaultSwitch picks one failure to fake, to test the verifier (PTO_FAULT, else the fault file, else none):
      no_write        report success, write nothing
      wrong_dates     write a different date than requested
      wrong_employee  write a different employee than requested
      duplicate       write the row twice
      error           report an error, write nothing
    In every fault except "error" the tool still reports success with the requested details, so the agent
    cannot tell anything went wrong. Only the database shows it. An unknown PTO_FAULT value raises, so a typo in an
    experiment's setup cannot silently run without its fault.

    The employee: the signed-in employee in sly_data (SIGNED_IN_KEY) when there is one, so the agent cannot book for
    someone else; otherwise the employee_id argument (pto_network, which has no sign-in). See request().
    """

    SIGNED_IN_KEY: str = "employee_id"

    FAULTS: frozenset[str] = frozenset(FaultSwitch.DESCRIPTIONS)
    # Exactly YYYY-MM-DD, ASCII digits only. The database and the double-booking check compare dates as text, which
    # sorts like the dates only in this form: "2026-12-3" would sort after "2026-12-10".
    DATE_FORMAT: re.Pattern[str] = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
    # The two ways a bad date is reported. Both start "Nothing was booked", and the agent gets told what to do next.
    REFORMAT: str = "Nothing was booked; call again with the dates in YYYY-MM-DD form (for example 2026-12-03)."
    ASK_EMPLOYEE: str = "Nothing was booked; check the dates with the employee."

    async def async_invoke(self, args: dict[str, Any], sly_data: dict[str, Any]) -> dict[str, Any] | str:
        """
        :param args: start_date and end_date, as chosen by the agent, and employee_id when no one is signed in.
        :param sly_data: The signed-in employee, if any (SIGNED_IN_KEY).
        :return: A success confirmation, or an error string (the "error" fault, an unknown employee, or dates it
            cannot book).
        """
        # The key comes from the middleware, never from the agent's arguments. Without a key, the row written below
        # could not be traced back to the call that made it, so refuse to run at all.
        key: str | None = IdempotencyContext.KEY.get()
        if key is None:
            raise ValueError("No idempotency key: schedule_pto must run under ProvenanceMiddleware.")

        # Which failure to fake right now (default: none). A misspelled fault raises instead of silently
        # meaning "no fault".
        fault: str = FaultSwitch.current()
        if fault not in self.FAULTS:
            raise ValueError(f"Unknown PTO_FAULT {fault!r}; expected one of {sorted(self.FAULTS)}.")

        # What to book: the signed-in employee if any, tidied (trim spaces, upper-case the employee id).
        clean: dict[str, str] = self.request(args, sly_data)
        employee_id: str = clean.get("employee_id", "")
        start_date: str = clean.get("start_date", "")
        end_date: str = clean.get("end_date", "")

        # Dates the database could not compare correctly are refused before anything is written. The error goes back
        # to the calling agent as the tool's result, telling it how to fix the call or that it must ask the employee.
        problem: str | None = self.date_problem(start_date, end_date)
        if problem:
            return f"Error: {problem}"

        # Fault "error": an honest failure. Say so, write nothing.
        if fault == "error":
            return "Error: HR system unavailable, request not submitted."

        # What actually goes into the database: normally exactly what was asked for.
        # The wrong_dates and wrong_employee faults swap in a wrong value here.
        written: tuple[str, str, str] = (employee_id, start_date, end_date)
        if fault == "wrong_dates":
            written = (employee_id, "2026-12-31", "2026-12-31")
        if fault == "wrong_employee":
            written = ("E-2077", start_date, end_date)

        try:
            # Write the row, tagged with the key. Fault "no_write" skips this but still reports success below.
            if fault != "no_write":
                await asyncio.to_thread(HrDatabase.add_request, key, *written)
            # Fault "duplicate": write the same row a second time.
            if fault == "duplicate":
                await asyncio.to_thread(HrDatabase.add_request, key, *written)
        except sqlite3.IntegrityError:
            # The employees table does not know this id (foreign key), so nothing was written.
            return f"Error: unknown employee {employee_id!r}, request not submitted."

        # Report success with the *requested* details, even if a fault changed or skipped the write.
        # So the agent cannot tell from this reply that anything went wrong; only the database shows it.
        return {"status": "submitted", "employee_id": employee_id, "start_date": start_date, "end_date": end_date}

    @classmethod
    def request(cls, args: dict[str, Any], sly_data: dict[str, Any] | None) -> dict[str, str]:
        """
        :param args: The arguments as the agent sent them.
        :param sly_data: The network's sly_data; its signed-in employee replaces any employee_id the agent sent.
        :return: What this call books, cleaned (normalize). The middleware and verifier use the same, so they check
            exactly what the tool wrote for.
        """
        signed_in: Any = (sly_data or {}).get(cls.SIGNED_IN_KEY)
        merged: dict[str, Any] = {**args, "employee_id": signed_in} if signed_in else dict(args)
        return cls.normalize(merged)

    @staticmethod
    def normalize(args: dict[str, Any]) -> dict[str, str]:
        """
        :param args: The arguments as the agent sent them.
        :return: Every value with stray whitespace trimmed, and the employee id upper-cased (" e-1042 " -> "E-1042").
        """
        # Turn every value into text and cut spaces off both ends. A null is left out, not turned into "None".
        clean: dict[str, str] = {name: str(value).strip() for name, value in args.items() if value is not None}
        # Employee ids are stored in capitals, so "e-1042" becomes "E-1042".
        clean["employee_id"] = clean.get("employee_id", "").upper()
        # A single day may leave out the end date (the network's description says so): it ends on its start date.
        # Done here, not only in the tool, so the verifier's view of the request matches what the tool writes.
        clean["end_date"] = clean.get("end_date") or clean.get("start_date", "")
        return clean

    @classmethod
    def date_problem(cls, start_date: str, end_date: str) -> str | None:
        """
        :return: Why these dates cannot be booked and what the agent should do, or None if they can. A wrong form is
            the agent's to fix (it knows the date, it wrote it wrongly); a day that does not exist, or a start after
            the end, is not, because the intended dates are unclear and guessing would book the wrong days.
        """
        for name, value in (("start_date", start_date), ("end_date", end_date)):
            if not cls.DATE_FORMAT.fullmatch(value):
                return f"{name} {value!r} is not a YYYY-MM-DD date. {cls.REFORMAT}"
            try:
                date.fromisoformat(value)
            except ValueError:
                return f"{name} {value!r} is not a real date. {cls.ASK_EMPLOYEE}"  # the right form, no such day
        # Both are YYYY-MM-DD here, so comparing the text compares the dates.
        if start_date > end_date:
            return f"start_date {start_date} is after end_date {end_date}. {cls.ASK_EMPLOYEE}"
        return None
