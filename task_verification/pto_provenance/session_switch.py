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

import uuid
from pathlib import Path

from task_verification.pto_provenance.hr_database import HrDatabase


class SessionSwitch:
    """
    Lets a demo start a fresh provenance record in a running agent server, without restarting it.

    The server keeps the record in memory (ProvenanceGraph), out of reach of other processes. A demo that wipes the
    HR database must also start a new record, or the old calls would come back pointing at rows that no longer
    exist. So the demo writes a new session id to session.txt, next to the HR database (as FaultSwitch does with
    fault.txt), and ProvenanceMiddleware starts a fresh record when it sees the id change.
    A new chat does not touch this file, so a new conversation keeps adding to the same record.
    """

    @classmethod
    def path(cls) -> Path:
        """:return: The session file, next to the HR database (so tests that move the database move it too)."""
        return HrDatabase.PATH.with_name("session.txt")

    @classmethod
    def current(cls) -> str | None:
        """:return: The session id in the file, or None if no demo has written one."""
        if not cls.path().exists():
            return None
        return cls.path().read_text(encoding="utf-8").strip() or None

    @classmethod
    def start_new(cls) -> str:
        """Write a new random session id. :return: It."""
        session: str = str(uuid.uuid4())
        cls.path().parent.mkdir(exist_ok=True)
        cls.path().write_text(session, encoding="utf-8")
        return session
