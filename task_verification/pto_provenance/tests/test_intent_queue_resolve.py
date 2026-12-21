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

from typing import Any

from task_verification.pto_provenance.intent_queue import IntentQueue
from task_verification.pto_provenance.pto_spec import PtoSpec


class TestIntentQueueResolve:
    """How a reserved request is settled from the verifier's verdict, and what survives the end of the turn."""

    DEC: str = PtoSpec.build("2026-12-22", "2026-12-26")
    JAN: str = PtoSpec.build("2027-01-05", "2027-01-05")

    def queue(self, *texts: str) -> tuple[IntentQueue, dict[str, Any]]:
        """:return: A queue over fresh sly_data holding these confirmed requests, and that sly_data."""
        sly_data: dict[str, Any] = {IntentQueue.KEY: list(texts)}
        return IntentQueue(sly_data), sly_data

    def test_verified_booking_is_committed(self) -> None:
        """The verifier found the row: the request moves from the reservation to the turn's bookings."""
        # Dec is reserved by call-1, then its verdict arrives: verified.
        queue, sly_data = self.queue(self.DEC)
        queue.label_call([("2026-12-22", "2026-12-26")], "call-1")
        assert queue.resolve("call-1", {"verdict": "verified", "problems": []}) == IntentQueue.COMMITTED
        # Booked, and no longer reserved.
        assert sly_data.get(IntentQueue.BOOKED_KEY) == [self.DEC]
        assert sly_data.get(IntentQueue.RESERVED_KEY) == {}

    def test_honest_failure_is_released_back_into_its_place(self) -> None:
        """Nothing was written (failure_confirmed): the request goes back where it was, so the line keeps its order."""
        # Confirmed: Dec, then Jan. Jan (second in line) is booked first, and the tool honestly fails.
        queue, sly_data = self.queue(self.DEC, self.JAN)
        queue.label_call([("2027-01-05", "2027-01-05")], "call-1")
        assert queue.resolve("call-1", {"verdict": "failure_confirmed", "problems": []}) == IntentQueue.RELEASED
        # Jan goes back to its old place, after Dec, not to the front or the end; nothing counts as booked.
        assert sly_data.get(IntentQueue.KEY) == [self.DEC, self.JAN]
        assert IntentQueue.BOOKED_KEY not in sly_data

    def test_unverified_booking_is_held_with_its_problems(self) -> None:
        """The database disagrees (not_verified): held for the employee, with the verifier's problems, not retried."""
        # Dec is reserved, then the verifier finds the tool wrote the 27th instead of the 26th.
        queue, sly_data = self.queue(self.DEC)
        queue.label_call([("2026-12-22", "2026-12-26")], "call-1")
        verification: dict[str, Any] = {"verdict": "not_verified", "problems": ["end_date: requested 26, written 27"]}
        assert queue.resolve("call-1", verification) == IntentQueue.HELD
        # Held with the verdict and problems, for the page to show the employee.
        assert queue.held() == [
            {"text": self.DEC, "verdict": "not_verified", "problems": ["end_date: requested 26, written 27"]}
        ]
        # Not put back in the queue, so the agent cannot book it again on its own.
        assert sly_data.get(IntentQueue.KEY) == []

    def test_booking_without_a_verdict_is_held(self) -> None:
        """No verdict at all: fail closed, and say why."""
        # Dec is reserved, and no verdict ever arrives (None), as when the tool raised.
        queue, _ = self.queue(self.DEC)
        queue.label_call([("2026-12-22", "2026-12-26")], "call-1")
        assert queue.unresolved() == ["call-1"]  # what the Front Man finds at the end of the turn
        assert queue.resolve("call-1", None) == IntentQueue.HELD
        # The problem says there was no verdict, so the employee knows why it is held.
        assert queue.held()[0].get("problems") == [IntentQueue.NO_VERDICT]
        assert not queue.unresolved()

    def test_resolve_of_a_call_that_reserved_nothing_does_nothing(self) -> None:
        """A blocked or drifted booking reserved nothing, so its verdict (if any) changes nothing."""
        # No label_call first, so call-1 has no reservation. A verdict for it must not book anything.
        queue, sly_data = self.queue(self.DEC)
        assert queue.resolve("call-1", {"verdict": "verified"}) == ""
        # sly_data is exactly as it was.
        assert sly_data == {IntentQueue.KEY: [self.DEC]}

    def test_start_turn_forgets_held_and_end_turn_keeps_them(self) -> None:
        """Held requests survive the end of the turn, to reach the client, and are cleared when the next one starts."""
        # Dec is held (no verdict), then the turn ends.
        queue, sly_data = self.queue(self.DEC)
        queue.label_call([("2026-12-22", "2026-12-26")], "call-1")
        queue.resolve("call-1", None)
        queue.end_turn()
        # Still there after the turn ends, because the page reads it from the turn's returned sly_data.
        assert [entry.get("text") for entry in sly_data.get(IntentQueue.HELD_KEY)] == [self.DEC]
        # The next turn starts: the page has shown it, so it is cleared.
        queue.start_turn()
        assert IntentQueue.HELD_KEY not in sly_data
