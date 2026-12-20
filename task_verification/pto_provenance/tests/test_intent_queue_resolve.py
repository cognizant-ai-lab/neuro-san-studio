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
        queue, sly_data = self.queue(self.DEC)
        queue.label_call([("2026-12-22", "2026-12-26")], "call-1")
        assert queue.resolve("call-1", {"verdict": "verified", "problems": []}) == IntentQueue.COMMITTED
        assert sly_data.get(IntentQueue.BOOKED_KEY) == [self.DEC]
        assert sly_data.get(IntentQueue.RESERVED_KEY) == {}

    def test_honest_failure_is_released_back_into_its_place(self) -> None:
        """Nothing was written (failure_confirmed): the request goes back where it was, so the line keeps its order."""
        queue, sly_data = self.queue(self.DEC, self.JAN)
        queue.label_call([("2027-01-05", "2027-01-05")], "call-1")
        assert queue.resolve("call-1", {"verdict": "failure_confirmed", "problems": []}) == IntentQueue.RELEASED
        assert sly_data.get(IntentQueue.KEY) == [self.DEC, self.JAN]
        assert IntentQueue.BOOKED_KEY not in sly_data

    def test_unverified_booking_is_held_with_its_problems(self) -> None:
        """The database disagrees (not_verified): held for the employee, with the verifier's problems, not retried."""
        queue, sly_data = self.queue(self.DEC)
        queue.label_call([("2026-12-22", "2026-12-26")], "call-1")
        verification: dict[str, Any] = {"verdict": "not_verified", "problems": ["end_date: requested 26, written 27"]}
        assert queue.resolve("call-1", verification) == IntentQueue.HELD
        assert queue.held() == [
            {"text": self.DEC, "verdict": "not_verified", "problems": ["end_date: requested 26, written 27"]}
        ]
        assert sly_data.get(IntentQueue.KEY) == []

    def test_booking_without_a_verdict_is_held(self) -> None:
        """No verdict at all: fail closed, and say why."""
        queue, _ = self.queue(self.DEC)
        queue.label_call([("2026-12-22", "2026-12-26")], "call-1")
        assert queue.unresolved() == ["call-1"]
        assert queue.resolve("call-1", None) == IntentQueue.HELD
        assert queue.held()[0].get("problems") == [IntentQueue.NO_VERDICT]
        assert not queue.unresolved()

    def test_resolve_of_a_call_that_reserved_nothing_does_nothing(self) -> None:
        """A blocked or drifted booking reserved nothing, so its verdict (if any) changes nothing."""
        queue, sly_data = self.queue(self.DEC)
        assert queue.resolve("call-1", {"verdict": "verified"}) == ""
        assert sly_data == {IntentQueue.KEY: [self.DEC]}

    def test_start_turn_forgets_held_and_end_turn_keeps_them(self) -> None:
        """Held requests survive the end of the turn, to reach the client, and are cleared when the next one starts."""
        queue, sly_data = self.queue(self.DEC)
        queue.label_call([("2026-12-22", "2026-12-26")], "call-1")
        queue.resolve("call-1", None)
        queue.end_turn()
        assert len(queue.held()) == 1
        queue.start_turn()
        assert IntentQueue.HELD_KEY not in sly_data
