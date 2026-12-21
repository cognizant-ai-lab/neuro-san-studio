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
import json
import logging
from pathlib import Path
from typing import Any
from typing import Awaitable
from typing import Callable

from apps.task_verification.hr_database_editor import HrDatabaseEditor
from apps.task_verification.record_check import RecordCheck
from apps.task_verification.record_tamperer import RecordTamperer


class TamperControls:
    """
    The presenter's controls on the demo page: check the record, forge it (shortcuts or a hand edit of any node), edit
    the HR database by hand, and put either back. Split from VerifierApp, which keeps the web server and the chat.

    Each handler takes the event's data from the page, does the work in a thread, then pushes the new state.
    """

    def __init__(
        self,
        record: Path,
        latest: dict[str, dict[str, Any]],
        broadcast: Callable[[str, dict[str, Any]], Awaitable[None]],
        push_state: Callable[[], Awaitable[None]],
    ) -> None:
        """
        :param record: The graph the middleware saves.
        :param latest: VerifierApp's latest events, resent to each page that opens; the check result goes there.
        :param broadcast: Sends an event to every open page.
        :param push_state: Sends the new snapshot to every page if it changed.
        """
        self.logger: logging.Logger = logging.getLogger(self.__class__.__name__)
        self.record: Path = record
        self.latest: dict[str, dict[str, Any]] = latest
        self.broadcast: Callable[[str, dict[str, Any]], Awaitable[None]] = broadcast
        self.push_state: Callable[[], Awaitable[None]] = push_state

    def handlers(self) -> dict[str, Callable[[dict[str, Any]], Awaitable[None]]]:
        """:return: The page events these controls answer, by name."""
        return {
            "check_record": self.on_check_record,
            "tamper": self.on_tamper,
            "edit_node": self.on_edit_node,
            "restore": self.on_restore,
            "edit_db": self.on_edit_db,
            "restore_db": self.on_restore_db,
        }

    async def on_tamper(self, data: dict[str, Any]) -> None:
        """Forge the saved record ("edit" or "rewrite") to show which check catches it."""
        try:
            await asyncio.to_thread(RecordTamperer(self.record).tamper, str(data.get("mode", "")))
        except (ValueError, LookupError, FileNotFoundError) as error:
            await self.broadcast("notice", {"error": str(error)})
        await self.push_state()

    async def on_edit_node(self, data: dict[str, Any]) -> None:
        """The presenter's own edit of one node's contents, keeping the hashes ("edit") or recomputing them."""
        try:
            index: int = int(data.get("index", -1))
            await asyncio.to_thread(
                RecordTamperer(self.record).edit,
                index,
                str(data.get("hash", "")),
                data.get("data"),
                str(data.get("mode", "")),
            )
        except (ValueError, TypeError, LookupError, FileNotFoundError) as error:
            await self.broadcast("notice", {"error": str(error)})
            return
        await self.push_state()
        await self.broadcast("node_edited", {"index": index})

    async def on_edit_db(self, data: dict[str, Any]) -> None:
        """The presenter's own change to the HR database: save a row, add one, or delete one."""
        action: str = str(data.get("action", ""))
        fields: dict[str, Any] = data.get("fields") or {}
        try:
            if not isinstance(fields, dict):
                raise ValueError("fields must be a JSON object.")
            if action == "save":
                await asyncio.to_thread(HrDatabaseEditor.update, int(data.get("request_id", -1)), fields)
            elif action == "add":
                await asyncio.to_thread(HrDatabaseEditor.add, fields)
            elif action == "delete":
                await asyncio.to_thread(HrDatabaseEditor.delete, int(data.get("request_id", -1)))
            else:
                raise ValueError(f"Unknown action {action!r}.")
        except (ValueError, TypeError, LookupError) as error:
            await self.broadcast("notice", {"error": str(error)})
            return
        await self.push_state()
        await self.broadcast("db_edited", {})

    async def on_restore_db(self, _data: dict[str, Any]) -> None:
        """Put the genuine HR database back."""
        await asyncio.to_thread(HrDatabaseEditor.restore)
        await self.push_state()

    async def on_restore(self, _data: dict[str, Any]) -> None:
        """Put the genuine record back."""
        await asyncio.to_thread(RecordTamperer(self.record).restore)
        await self.push_state()

    async def on_check_record(self, _data: dict[str, Any]) -> None:
        """Check Session: check the saved record's integrity once, now, and show the result on every page."""
        try:
            self.latest["record_check"] = await asyncio.to_thread(RecordCheck(self.record).run)
        except FileNotFoundError:
            await self.broadcast("notice", {"error": "No record yet."})
            return
        except json.JSONDecodeError as error:
            self.logger.warning("Read the record mid-write while checking it: %s", error)
            await self.broadcast("notice", {"error": "Record busy, try again."})
            return
        await self.broadcast("record_check", self.latest.get("record_check"))
