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
from pathlib import Path
from typing import Any

from task_verification.pto_provenance.hr_database import HrDatabase


class HrDatabaseEditor:
    """
    Demo only: lets the presenter change the HR database by hand, the way someone with database access might after
    the verifier checked it. The record keeps what the database showed at check time, so Check Session still passes;
    the request card's re-check against the database is what shows the change.

    The only writer besides the scheduling tool, and only here in the app: pto_provenance/ is untouched. Before the
    first edit it copies the genuine database to a backup, so restore() can put it back (any booking made after
    that first edit goes too). request_id and created_at are not editable.
    """

    FIELDS: tuple[str, ...] = ("idempotency_key", "employee_id", "start_date", "end_date", "status")

    @staticmethod
    def backup_path() -> Path:
        """:return: Where the genuine database is kept while edits are on disk, next to hr.db."""
        return HrDatabase.PATH.with_name(f"{HrDatabase.PATH.stem}.genuine.db")

    @classmethod
    def is_edited(cls) -> bool:
        """:return: True while hand edits are on disk (a backup of the genuine database exists)."""
        return cls.backup_path().exists()

    @classmethod
    def update(cls, request_id: int, fields: dict[str, Any]) -> None:
        """
        Change one row.

        :raises ValueError: For a field that is not editable, an empty value, or an unknown employee.
        :raises LookupError: If there is no such row.
        """
        values: dict[str, str] = cls.checked(fields)
        assignments: str = ", ".join(f"{name} = ?" for name in values)  # names come from FIELDS, never the page
        changed: int = cls.write(
            f"UPDATE pto_requests SET {assignments} WHERE request_id = ?", (*values.values(), request_id)
        )
        if not changed:
            raise LookupError(f"No row {request_id}.")

    @classmethod
    def add(cls, fields: dict[str, Any]) -> None:
        """
        Add a row no request made.

        :raises ValueError: For a missing or empty field, or an unknown employee.
        """
        values: dict[str, str] = cls.checked(fields)
        missing: list[str] = [name for name in cls.FIELDS if name not in values]
        if missing:
            raise ValueError(f"Missing {', '.join(missing)}.")
        columns: str = ", ".join(values)
        cls.write(f"INSERT INTO pto_requests ({columns}) VALUES ({', '.join('?' * len(values))})", values.values())

    @classmethod
    def delete(cls, request_id: int) -> None:
        """
        Remove one row.

        :raises LookupError: If there is no such row.
        """
        if not cls.write("DELETE FROM pto_requests WHERE request_id = ?", (request_id,)):
            raise LookupError(f"No row {request_id}.")

    @classmethod
    def restore(cls) -> bool:
        """:return: True if edits were on disk and the genuine database is back; False if there were none."""
        if not cls.is_edited():
            return False
        cls.copy(cls.backup_path(), HrDatabase.PATH)
        cls.backup_path().unlink()
        return True

    @classmethod
    def checked(cls, fields: dict[str, Any]) -> dict[str, str]:
        """
        :return: The fields as text, in FIELDS order.
        :raises ValueError: For a field that is not editable or an empty value.
        """
        unknown: list[str] = [name for name in fields if name not in cls.FIELDS]
        if unknown:
            raise ValueError(f"Not editable: {', '.join(unknown)}.")
        values: dict[str, str] = {name: str(fields.get(name)).strip() for name in cls.FIELDS if name in fields}
        empty: list[str] = [name for name, value in values.items() if not value]
        if empty:
            raise ValueError(f"Empty {', '.join(empty)}.")
        return values

    @classmethod
    def write(cls, sql: str, parameters: Any) -> int:
        """
        Back up the genuine database once, then run one statement with the foreign keys enforced.

        :return: How many rows it changed.
        :raises ValueError: If the employee does not exist.
        """
        if not cls.is_edited():
            cls.copy(HrDatabase.PATH, cls.backup_path())
        try:
            with closing(sqlite3.connect(HrDatabase.PATH)) as db:
                db.execute("PRAGMA foreign_keys = ON")
                with db:  # commits, or rolls back on error
                    return db.execute(sql, tuple(parameters)).rowcount
        except sqlite3.IntegrityError as error:
            raise ValueError("Unknown employee_id.") from error

    @staticmethod
    def copy(source: Path, target: Path) -> None:
        """Copy a database with SQLite's backup API, which is safe while the tool may be writing to it."""
        with closing(sqlite3.connect(source)) as source_db, closing(sqlite3.connect(target)) as target_db:
            source_db.backup(target_db)
