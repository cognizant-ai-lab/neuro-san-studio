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

import sqlite3
from contextlib import closing
from typing import Any

from task_verification.pto_provenance.hr_database import HrDatabase


class HrDatabaseView:  # pylint: disable=too-few-public-methods
    """
    Demo only: the whole spoof HR database, for the page's live table.

    Opens its own read-only connection, the same way HrDatabase.requests_with_key() does for the verifier, so the
    page can never change the system of record it is showing. Kept in the app so pto_provenance/ stays untouched.
    """

    # The verifier's lookup, as HrDatabase.requests_with_key() runs it; shown on each request card.
    VERIFIER_QUERY: str = "SELECT * FROM pto_requests WHERE idempotency_key = ?"

    @staticmethod
    def read() -> dict[str, Any]:
        """
        :return: path, employees and requests (every PTO row, oldest first); empty lists before the database exists.
        :raises sqlite3.OperationalError: If the database is being re-created at that moment; ask again.
        """
        if not HrDatabase.PATH.exists():
            return {"path": str(HrDatabase.PATH), "employees": [], "requests": []}
        with closing(sqlite3.connect(f"file:{HrDatabase.PATH}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            employees: list[dict[str, Any]] = [
                dict(row) for row in db.execute("SELECT * FROM employees ORDER BY employee_id")
            ]
            requests: list[dict[str, Any]] = [
                dict(row) for row in db.execute("SELECT * FROM pto_requests ORDER BY request_id")
            ]
        return {"path": str(HrDatabase.PATH), "employees": employees, "requests": requests}
