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
    with the confirming message. The LLMs never see sly_data, so the agents cannot read or change it. Every agent in
    one network shares the same sly_data dictionary (neuro-san's calling_activation.py), so a request taken off the
    queue by one agent's middleware is gone for all of them.

    A booking that matches a request does not use it up at once, since the tool may still fail:
      reserve  label_call moves the request to sly_data["pto_reserved"] under the call's id, before the tool runs,
               so a second booking of the same request finds nothing to match, even while the first is running.
      resolve  after the tool runs, the verifier's verdict for that call (ProvenanceMiddleware) decides:
                 verified           commit: the request moves to sly_data["pto_booked"]
                 failure_confirmed  release: an honest failure wrote nothing, so the request goes back in line
                 anything else      hold: the request moves to sly_data["pto_held"] with the problems, for the
                                    employee to check; a booking with no verdict (the tool raised, or no verifier)
                                    is held too, when the turn ends
    The Front Man clears pto_booked and pto_reserved when the turn ends (end_turn), so a hop after the booking is told
    apart from a hop in a turn with nothing confirmed. pto_held goes back to the client with the answer, and is
    cleared when the next turn starts (start_turn).

    Labels, one per hop:
      match            the dates found are a confirmed request (for a booking call: the next one in line)
      drift            dates were found that match no confirmed request
      out_of_order     a booking call matches a confirmed request, but not the next one in line
      no_dates         no dates in the expected format were found
      unexpected_call  a booking call while nothing is confirmed
      not_executed     a confirmed request still in the queue when the turn ended
      after_booking    an agent hop after everything confirmed this turn was booked (or held)
      unchecked        an agent hop in a turn with nothing confirmed: recorded, with nothing to check it against
      held             a booking that ran but was not verified: held for the employee to check
    A booking runs only with a BOOKABLE label; IntentMonitorMiddleware blocks the others.
    """

    KEY: str = "pto_queue"
    BOOKED_KEY: str = "pto_booked"
    RESERVED_KEY: str = "pto_reserved"
    HELD_KEY: str = "pto_held"
    MATCH: str = "match"
    DRIFT: str = "drift"
    OUT_OF_ORDER: str = "out_of_order"
    NO_DATES: str = "no_dates"
    UNEXPECTED_CALL: str = "unexpected_call"
    NOT_EXECUTED: str = "not_executed"
    AFTER_BOOKING: str = "after_booking"
    UNCHECKED: str = "unchecked"
    HELD: str = "held"
    BOOKABLE: frozenset[str] = frozenset({MATCH, OUT_OF_ORDER})  # booking labels that are a confirmed request
    # What resolve did with a reserved request.
    COMMITTED: str = "committed"
    RELEASED: str = "released"
    NO_VERDICT: str = "no verdict from the verifier: the booking may or may not have been made"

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
        # Missing: a throwaway empty list, so reading never adds the key to sly_data.
        if value is None:
            return []
        # Not a list (sly_data is a plain dict anyone could write to): log it and treat it as empty, not crash.
        if not isinstance(value, list):
            self.logger.error("sly_data[%r] is a %s, not a list; ignoring it", key, type(value).__name__)
            return []
        # The list itself, not a copy, so a caller's remove or insert changes the queue in sly_data.
        return value

    def pending(self) -> list[tuple[str, tuple[str, str]]]:
        """:return: (text, (start_date, end_date)) per valid confirmed request, in order; invalid ones are logged."""
        pending: list[tuple[str, tuple[str, str]]] = []
        # Parse each confirmed text for its dates; a text that does not parse is skipped, so it can never match.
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
        # Nothing waiting: compare against what this turn already took off the queue, if anything.
        if not self.active():
            booked: list[tuple[str, str]] = self.booked_dates()
            return self.result(self.AFTER_BOOKING if booked else self.UNCHECKED, found, booked, [])
        # Every date range in the message must be a confirmed request; one that is not makes the hop drift.
        expected: list[tuple[str, str]] = [dates for _text, dates in self.pending()]
        unmatched: list[tuple[str, str]] = [dates for dates in found if dates not in expected]
        label: str = self.NO_DATES if not found else self.DRIFT if unmatched else self.MATCH
        return self.result(label, found, expected, unmatched)

    def label_call(self, found: list[tuple[str, str]], call_id: str = "") -> dict[str, Any]:
        """
        Label a booking call. A call that matches a confirmed request takes it off the queue and reserves it for this
        call, until resolve says whether it was booked. A drifted call takes nothing: the confirmed request was not
        booked, so it stays and ends the turn as not_executed.

        :param found: The dates found in the call (HopDates); only the first pair is the booking.
        :param call_id: The tool call's id, which the verifier's verdict for it is filed under.
        """
        pending: list[tuple[str, tuple[str, str]]] = self.pending()
        expected: list[tuple[str, str]] = [dates for _text, dates in pending]
        # Nothing confirmed: any booking is unexpected, and all of its dates are unmatched.
        if not pending:
            return self.result(self.UNEXPECTED_CALL, found, expected, found)
        # No dates in the expected format: nothing to match, so the booking cannot be checked.
        if not found:
            return self.result(self.NO_DATES, found, expected, [])
        # The tool books one range, so look for the waiting request with exactly the call's first range.
        booked: tuple[str, str] = found[0]
        for position, (text, dates) in enumerate(pending):
            if dates == booked:
                # Take it off the queue and reserve it, remembering its place in line in case it is released.
                texts: list[str] = self.texts()
                index: int = texts.index(text)
                texts.remove(text)
                self.reserved(create=True)[call_id] = {"text": text, "index": index}
                # Both are bookable: out_of_order only notes that the agent skipped ahead in line.
                label: str = self.MATCH if position == 0 else self.OUT_OF_ORDER
                return self.result(label, found, expected, [])
        # No waiting request has these dates: not what the employee confirmed.
        return self.result(self.DRIFT, found, expected, [booked])

    def leftovers(self) -> list[dict[str, Any]]:
        """:return: A not_executed result for each confirmed request still waiting."""
        return [self.result(self.NOT_EXECUTED, [], [dates], [dates]) for _text, dates in self.pending()]

    def resolve(self, call_id: str, verification: dict[str, Any] | None) -> str:
        """
        Settle the request a booking call reserved, from the verifier's verdict on that call.

        :param call_id: The booking call's id, as given to label_call.
        :param verification: The verifier's result for the call (verdict and problems), or None if there is none.
        :return: COMMITTED, RELEASED or HELD; empty if the call reserved nothing.
        """
        # Take the reservation out first, so whatever the verdict, the call is settled only once.
        reservation: dict[str, Any] | None = self.reserved().pop(call_id, None)
        if reservation is None:
            return ""
        text: str = str(reservation.get("text"))
        verdict: Any = verification.get("verdict") if verification else None
        # The verdicts are PtoVerifier's (pto_verifier.py).
        # Verified: the leave is in the database, so the request is used up.
        if verdict == "verified":
            self.sly_data.setdefault(self.BOOKED_KEY, []).append(text)
            return self.COMMITTED
        # Honest failure: nothing was written, so the request goes back to its place in line for a retry.
        if verdict == "failure_confirmed":
            self.texts_for_release().insert(int(reservation.get("index", 0)), text)
            return self.RELEASED
        # Anything else, or no verdict: a row may or may not exist, so hold it for the employee, not the agent.
        problems: list[str] = [str(problem) for problem in (verification or {}).get("problems") or []]
        self.sly_data.setdefault(self.HELD_KEY, []).append(
            {"text": text, "verdict": verdict, "problems": problems or [self.NO_VERDICT]}
        )
        return self.HELD

    def unresolved(self) -> list[str]:
        """:return: The ids of booking calls whose request is still reserved: they never got a verdict."""
        return list(self.reserved())

    def reserved(self, create: bool = False) -> dict[str, dict[str, Any]]:
        """
        :param create: Add the reservations to sly_data if absent, so a new one can be written into them.
        :return: The live reservations by call id ({text, index}), changed in place; empty if absent or invalid.
        """
        # A writer (label_call) needs the real dict in sly_data, so create it; a reader must not add the key.
        if create and self.sly_data.get(self.RESERVED_KEY) is None:
            self.sly_data[self.RESERVED_KEY] = {}
        value: Any = self.sly_data.get(self.RESERVED_KEY)
        if value is None:
            return {}
        # Not a dict: log it and treat it as empty, as live_list does for the lists.
        if not isinstance(value, dict):
            self.logger.error("sly_data[%r] is a %s, not a dict; ignoring it", self.RESERVED_KEY, type(value).__name__)
            return {}
        return value

    def held(self) -> list[dict[str, Any]]:
        """:return: The requests held for the employee to check this turn ({text, verdict, problems})."""
        value: Any = self.sly_data.get(self.HELD_KEY)
        return value if isinstance(value, list) else []

    def texts_for_release(self) -> list[str]:
        """:return: The live queue list, created if absent, so a released request can be put back in it."""
        # A safeguard: the queue is there whenever a request was reserved from it, but if not, start a new one.
        if self.sly_data.get(self.KEY) is None:
            self.sly_data[self.KEY] = []
        return self.texts()

    def booked_dates(self) -> list[tuple[str, str]]:
        """
        :return: (start_date, end_date) of each request taken off the queue this turn: booked, being booked or held.
            Invalid entries are logged.
        """
        # Everything this turn took off the queue, wherever it went: booked, still reserved, or held.
        taken: list[str] = (
            self.booked()
            + [str(reservation.get("text")) for reservation in self.reserved().values()]
            + [str(entry.get("text")) for entry in self.held() if isinstance(entry, dict)]
        )
        dates: list[tuple[str, str]] = []
        # Parse each text for its dates, as pending() does for the queue.
        for text in taken:
            try:
                dates.append(PtoSpec.dates(str(text)))
            except ValueError as error:
                self.logger.error("Ignoring a booked request that does not parse: %s", error)
        return dates

    def start_turn(self) -> None:
        """Forget the last turn's held requests: the client has already shown them."""
        self.sly_data.pop(self.HELD_KEY, None)

    def end_turn(self) -> None:
        """
        Forget what this turn booked, so the next turn's hops start from nothing confirmed. Resolve every reservation
        first (IntentMonitorMiddleware.aafter_agent): one left here is dropped. Held requests stay, for the client.
        """
        # The queue is not cleared here: a request still in it was recorded as not_executed (aafter_agent).
        self.sly_data.pop(self.BOOKED_KEY, None)
        self.sly_data.pop(self.RESERVED_KEY, None)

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
