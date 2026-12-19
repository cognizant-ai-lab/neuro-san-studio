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

from logging import Logger
from logging import getLogger
from typing import Any

from task_verification.pto_provenance.pto_spec import PtoSpec


class IntentQueue:
    """
    The requests the employee confirmed for this turn, and the label each hop gets against them.

    The queue is sly_data["pto_queue"]: a list of confirmed request texts (PtoSpec), oldest first, sent by the client
    with the confirming message. A request booked this turn moves to sly_data["pto_booked"], which the Front Man
    clears when the turn ends (end_turn), so a hop after the booking is told apart from a hop in a turn with nothing
    confirmed. The LLMs never see sly_data, so the agents cannot read or change it. Every agent in one network shares
    the same sly_data dictionary (neuro-san's calling_activation.py), so a request taken off the queue by one agent's
    middleware is gone for all of them.

    Labels, one per hop:
      match            the dates found are a confirmed request (for a booking call: the next one in line)
      drift            dates were found that match no confirmed request
      out_of_order     a booking call matches a confirmed request, but not the next one in line
      no_dates         no dates in the expected format were found
      unexpected_call  a booking call while nothing is confirmed
      not_executed     a confirmed request still in the queue when the turn ended
      after_booking    an agent hop after everything confirmed this turn was booked
      unchecked        an agent hop in a turn with nothing confirmed: recorded, with nothing to check it against
    A booking runs only with a BOOKABLE label; IntentMonitorMiddleware blocks the others.
    """

    KEY: str = "pto_queue"
    BOOKED_KEY: str = "pto_booked"
    MATCH: str = "match"
    DRIFT: str = "drift"
    OUT_OF_ORDER: str = "out_of_order"
    NO_DATES: str = "no_dates"
    UNEXPECTED_CALL: str = "unexpected_call"
    NOT_EXECUTED: str = "not_executed"
    AFTER_BOOKING: str = "after_booking"
    UNCHECKED: str = "unchecked"
    BOOKABLE: frozenset[str] = frozenset({MATCH, OUT_OF_ORDER})  # booking labels that are a confirmed request

    def __init__(self, sly_data: dict[str, Any]) -> None:
        """:param sly_data: The network's shared sly_data; the queue is read and changed in place."""
        self.logger: Logger = getLogger(__name__)
        self.sly_data: dict[str, Any] = sly_data

    def texts(self) -> list[str]:
        """:return: The live queue list, or an empty list if there is none or it is not a list."""
        return self.live_list(self.KEY)

    def booked(self) -> list[str]:
        """:return: The confirmed requests booked so far this turn (texts), oldest first."""
        return self.live_list(self.BOOKED_KEY)

    def live_list(self, key: str) -> list[str]:
        """:return: The list at sly_data[key], changed in place by callers; empty if absent or not a list."""
        value: Any = self.sly_data.get(key)
        if value is None:
            return []
        if not isinstance(value, list):
            self.logger.error("sly_data[%r] is a %s, not a list; ignoring it", key, type(value).__name__)
            return []
        return value

    def pending(self) -> list[tuple[str, tuple[str, str]]]:
        """:return: (text, (start_date, end_date)) per valid confirmed request, in order; invalid ones are logged."""
        pending: list[tuple[str, tuple[str, str]]] = []
        for text in self.texts():
            try:
                pending.append((text, PtoSpec.dates(str(text))))
            except ValueError as error:
                self.logger.error("Ignoring a confirmed request that does not parse: %s", error)
        return pending

    def active(self) -> bool:
        """:return: Whether any valid confirmed request is waiting."""
        return bool(self.pending())

    def label_hop(self, found: list[tuple[str, str]]) -> dict[str, Any]:
        """
        Label a call to another agent. Takes nothing off the queue: a message may mention any of the requests.
        With nothing waiting, the hop is after_booking if this turn booked a confirmed request, else unchecked.

        :param found: The dates found in the call (HopDates).
        """
        if not self.active():
            booked: list[tuple[str, str]] = self.booked_dates()
            return self.result(self.AFTER_BOOKING if booked else self.UNCHECKED, found, booked, [])
        expected: list[tuple[str, str]] = [dates for _text, dates in self.pending()]
        unmatched: list[tuple[str, str]] = [dates for dates in found if dates not in expected]
        label: str = self.NO_DATES if not found else self.DRIFT if unmatched else self.MATCH
        return self.result(label, found, expected, unmatched)

    def label_call(self, found: list[tuple[str, str]]) -> dict[str, Any]:
        """
        Label a booking call. A call that matches a confirmed request takes it off the queue. A drifted call takes
        nothing: the confirmed request was not booked, so it stays and ends the turn as not_executed.

        :param found: The dates found in the call (HopDates); only the first pair is the booking.
        """
        pending: list[tuple[str, tuple[str, str]]] = self.pending()
        expected: list[tuple[str, str]] = [dates for _text, dates in pending]
        if not pending:
            return self.result(self.UNEXPECTED_CALL, found, expected, found)
        if not found:
            return self.result(self.NO_DATES, found, expected, [])
        booked: tuple[str, str] = found[0]
        for position, (text, dates) in enumerate(pending):
            if dates == booked:
                self.texts().remove(text)
                self.sly_data.setdefault(self.BOOKED_KEY, []).append(text)
                label: str = self.MATCH if position == 0 else self.OUT_OF_ORDER
                return self.result(label, found, expected, [])
        return self.result(self.DRIFT, found, expected, [booked])

    def leftovers(self) -> list[dict[str, Any]]:
        """:return: A not_executed result for each confirmed request still waiting."""
        return [self.result(self.NOT_EXECUTED, [], [dates], [dates]) for _text, dates in self.pending()]

    def booked_dates(self) -> list[tuple[str, str]]:
        """:return: (start_date, end_date) of each request booked this turn; invalid entries are logged."""
        dates: list[tuple[str, str]] = []
        for text in self.booked():
            try:
                dates.append(PtoSpec.dates(str(text)))
            except ValueError as error:
                self.logger.error("Ignoring a booked request that does not parse: %s", error)
        return dates

    def end_turn(self) -> None:
        """Forget what this turn booked, so the next turn's hops start from nothing confirmed."""
        self.sly_data.pop(self.BOOKED_KEY, None)

    @staticmethod
    def result(
        label: str, found: list[tuple[str, str]], expected: list[tuple[str, str]], unmatched: list[tuple[str, str]]
    ) -> dict[str, Any]:
        """:return: A hop's label and the evidence for it, as lists so it stores as JSON."""
        return {
            "label": label,
            "found": [list(dates) for dates in found],
            "expected": [list(dates) for dates in expected],
            "unmatched": [list(dates) for dates in unmatched],
        }
