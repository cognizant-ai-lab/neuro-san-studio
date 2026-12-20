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

from task_verification.pto_provenance.hop_dates import HopDates
from task_verification.pto_provenance.intent_queue import IntentQueue
from task_verification.pto_provenance.pto_spec import PtoSpec


class TestIntentQueue:
    """Each label, from the dates found in a hop and the confirmed requests in sly_data."""

    DEC: str = PtoSpec.build("2026-12-22", "2026-12-26")
    JAN: str = PtoSpec.build("2027-01-05", "2027-01-05")

    def queue(self, *texts: str) -> tuple[IntentQueue, dict[str, Any]]:
        """:return: A queue over fresh sly_data holding these confirmed requests, and that sly_data."""
        sly_data: dict[str, Any] = {IntentQueue.KEY: list(texts)}
        return IntentQueue(sly_data), sly_data

    def test_agent_hop_with_confirmed_dates_matches(self) -> None:
        """An agent passes the dates on in the format: match, and the queue is untouched."""
        # Confirmed: Dec 22-26. HR's message to AbsenceManagement carries exactly those dates.
        queue, sly_data = self.queue(self.DEC)
        found: list[tuple[str, str]] = HopDates.extract({"inquiry": "Book PTO: 2026-12-22 to 2026-12-26 for E-1042"})
        assert queue.label_hop(found).get("label") == IntentQueue.MATCH
        # A hop only passes a message on, so the request stays in the queue for the booking.
        assert sly_data.get(IntentQueue.KEY) == [self.DEC]

    def test_agent_hop_with_other_dates_drifts(self) -> None:
        """An agent passes on a day it was not given: drift, naming the dates that match nothing."""
        # Confirmed: Dec 22-26. The message says Dec 22-27, one day more.
        queue, _ = self.queue(self.DEC)
        check: dict[str, Any] = queue.label_hop(HopDates.extract({"inquiry": "PTO: 2026-12-22 to 2026-12-27"}))
        # The evidence: the wrong range (unmatched) next to what was confirmed (expected).
        assert check.get("label") == IntentQueue.DRIFT
        assert check.get("unmatched") == [["2026-12-22", "2026-12-27"]]
        assert check.get("expected") == [["2026-12-22", "2026-12-26"]]

    def test_agent_hop_without_the_format_has_no_dates(self) -> None:
        """Dates in prose do not count: only the injected format is read."""
        # The right dates, but written in words, not YYYY-MM-DD: HopDates finds nothing to compare.
        queue, _ = self.queue(self.DEC)
        assert queue.label_hop(HopDates.extract({"inquiry": "Book Dec 22 to Dec 26"})).get("label") == "no_dates"

    def test_booking_in_line_matches_and_is_reserved(self) -> None:
        """A booking of the next request in line: match, and it moves from the queue to a reservation for the call."""
        # Confirmed: Dec, then Jan. Call call-1 books Dec, the first in line.
        queue, sly_data = self.queue(self.DEC, self.JAN)
        check: dict[str, Any] = queue.label_call(
            HopDates.extract({"start_date": "2026-12-22", "end_date": "2026-12-26"}), "call-1"
        )
        # The label and its evidence: expected lists every request waiting when the call came in.
        assert check.get("label") == IntentQueue.MATCH
        assert check.get("expected") == [["2026-12-22", "2026-12-26"], ["2027-01-05", "2027-01-05"]]
        assert check.get("unmatched") == []
        # Dec leaves the queue and is reserved under the call's id, with its place in line (0) for a release.
        assert sly_data.get(IntentQueue.KEY) == [self.JAN]
        assert sly_data.get(IntentQueue.RESERVED_KEY) == {"call-1": {"text": self.DEC, "index": 0}}
        assert IntentQueue.BOOKED_KEY not in sly_data  # not booked until the verifier says so

    def test_booking_without_dates_is_not_bookable(self) -> None:
        """A booking whose dates cannot be read is no_dates, books nothing off the queue, and would be blocked."""
        # The booking has a start date but no end date. HopDates needs both, so it finds no range at all.
        queue, sly_data = self.queue(self.DEC)
        check: dict[str, Any] = queue.label_call(HopDates.extract({"start_date": "2026-12-22"}))
        # no_dates is not bookable, so the monitor would block this call.
        assert check.get("label") == IntentQueue.NO_DATES
        assert check.get("label") not in IntentQueue.BOOKABLE
        # Nothing moved: the request is still waiting, and nothing was booked or reserved.
        assert sly_data.get(IntentQueue.KEY) == [self.DEC]
        assert IntentQueue.BOOKED_KEY not in sly_data
        assert IntentQueue.RESERVED_KEY not in sly_data

    def test_same_dates_confirmed_twice_allow_two_bookings(self) -> None:
        """Each confirmation pays for one booking: two confirmations of the same dates allow two, and no third."""
        # The employee confirmed Dec 22-26 twice. Three bookings of those dates follow, none verified yet.
        queue, sly_data = self.queue(self.DEC, self.DEC)
        dates: list[tuple[str, str]] = [("2026-12-22", "2026-12-26")]
        # The first uses up one confirmation,
        assert queue.label_call(dates, "call-1").get("label") == IntentQueue.MATCH
        assert sly_data.get(IntentQueue.KEY) == [self.DEC]
        # the second uses up the other, even while call-1 is still waiting for its verdict,
        assert queue.label_call(dates, "call-2").get("label") == IntentQueue.MATCH
        assert sly_data.get(IntentQueue.KEY) == []
        # and the third finds nothing left, so it would be blocked.
        assert queue.label_call(dates, "call-3").get("label") == IntentQueue.UNEXPECTED_CALL
        # Two separate reservations, one per call id: neither overwrote the other.
        assert queue.unresolved() == ["call-1", "call-2"]

    def test_booking_is_judged_on_its_first_dates_only(self) -> None:
        """A call that carries two date pairs books the first: only that request leaves the queue."""
        # One call carrying both confirmed ranges. The tool books one range, the first.
        queue, sly_data = self.queue(self.DEC, self.JAN)
        check: dict[str, Any] = queue.label_call([("2026-12-22", "2026-12-26"), ("2027-01-05", "2027-01-05")])
        # Only Dec is taken; Jan waits for a booking of its own.
        assert check.get("label") == IntentQueue.MATCH
        assert sly_data.get(IntentQueue.KEY) == [self.JAN]

    def test_booking_out_of_line_is_out_of_order(self) -> None:
        """Booking the second request first is labeled out_of_order, not drift, and takes that request off."""
        # Confirmed: Dec, then Jan. The agent books Jan first.
        queue, sly_data = self.queue(self.DEC, self.JAN)
        check: dict[str, Any] = queue.label_call(
            HopDates.extract({"start_date": "2027-01-05", "end_date": "2027-01-05"})
        )
        # Still a confirmed request, so still bookable; the label only notes it skipped ahead. Dec keeps waiting.
        assert check.get("label") == IntentQueue.OUT_OF_ORDER
        assert sly_data.get(IntentQueue.KEY) == [self.DEC]

    def test_booking_of_other_dates_drifts_and_leaves_the_request(self) -> None:
        """A wrong booking is drift; the confirmed request was not booked, so it stays and ends as not_executed."""
        # Confirmed: Dec 22-26. The booking starts a day late, Dec 23.
        queue, sly_data = self.queue(self.DEC)
        check: dict[str, Any] = queue.label_call(
            HopDates.extract({"start_date": "2026-12-23", "end_date": "2026-12-26"})
        )
        assert check.get("label") == IntentQueue.DRIFT
        assert check.get("unmatched") == [["2026-12-23", "2026-12-26"]]
        # The real request was never booked: it stays in the queue, and the end of the turn reports it.
        assert sly_data.get(IntentQueue.KEY) == [self.DEC]
        assert [left.get("label") for left in queue.leftovers()] == [IntentQueue.NOT_EXECUTED]

    def test_booking_with_nothing_confirmed_is_unexpected(self) -> None:
        """A booking nobody confirmed."""
        # An empty queue: the employee confirmed nothing, yet the agent books.
        queue, _ = self.queue()
        check: dict[str, Any] = queue.label_call(
            HopDates.extract({"start_date": "2026-12-22", "end_date": "2026-12-26"})
        )
        # All of its dates count as unmatched, since nothing was confirmed.
        assert check.get("label") == IntentQueue.UNEXPECTED_CALL
        assert check.get("unmatched") == [["2026-12-22", "2026-12-26"]]

    def test_agent_hop_with_nothing_confirmed_is_unchecked(self) -> None:
        """An ordinary turn: the hop is recorded, with nothing to check it against."""
        # An empty queue and a question with no booking in it: recorded, but nothing to compare against.
        queue, _ = self.queue()
        check: dict[str, Any] = queue.label_hop(HopDates.extract({"inquiry": "How many PTO days do I have left?"}))
        assert check.get("label") == IntentQueue.UNCHECKED
        assert check.get("expected") == []

    def test_agent_hop_after_the_booking_is_after_booking(self) -> None:
        """Once the turn's request is booked, a further hop is after_booking, naming what was booked."""
        # Dec is booked and verified, so the queue is empty.
        queue, sly_data = self.queue(self.DEC)
        queue.label_call(HopDates.extract({"start_date": "2026-12-22", "end_date": "2026-12-26"}), "call-1")
        queue.resolve("call-1", {"verdict": "verified", "problems": []})
        # Then an agent hop mentions Dec again, for example HR's Fulfill after the booking.
        check: dict[str, Any] = queue.label_hop(HopDates.extract({"inquiry": "PTO: 2026-12-22 to 2026-12-26"}))
        # It is compared with what this turn booked, not labeled unchecked.
        assert check.get("label") == IntentQueue.AFTER_BOOKING
        assert check.get("expected") == [["2026-12-22", "2026-12-26"]]
        assert sly_data.get(IntentQueue.BOOKED_KEY) == [self.DEC]

    def test_end_turn_forgets_the_booking(self) -> None:
        """After end_turn, the next turn's hops are unchecked again."""
        # Dec is taken off the queue (reserved), then the turn ends.
        queue, _ = self.queue(self.DEC)
        queue.label_call(HopDates.extract({"start_date": "2026-12-22", "end_date": "2026-12-26"}))
        queue.end_turn()
        # Nothing waiting and nothing taken this turn any more: a hop now is unchecked, not after_booking.
        assert queue.label_hop([]).get("label") == IntentQueue.UNCHECKED

    def test_unparseable_confirmed_text_is_ignored(self) -> None:
        """A confirmed text that is not a valid request does not count as waiting."""
        # "tomorrow" is not a date PtoSpec can read, so the request has no dates to match: it is skipped.
        queue, _ = self.queue("request: pto\nstart_date: tomorrow\nend_date: tomorrow")
        assert not queue.active()
