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
from typing import Awaitable
from typing import Callable
from typing import override

from langchain.agents.middleware.types import AgentMiddleware
from langchain.agents.middleware.types import ModelRequest
from langchain.agents.middleware.types import ModelResponse
from langchain_core.messages import SystemMessage
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command
from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.hop_dates import HopDates
from task_verification.pto_provenance.intent_queue import IntentQueue
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph
from task_verification.pto_provenance.provenance_middleware import ProvenanceMiddleware
from task_verification.pto_provenance.pto_spec import PtoSpec


class IntentMonitorMiddleware(AgentMiddleware):
    """
    Watches what one agent passes on, records every hop, and labels it against the requests the employee confirmed.

    Portable: put one on each agent of a chain, configured in the network's HOCON. It needs sly_data, which
    neuro-san passes in when the config asks for it ("args": {"sly_data": true}); see neuro-san's
    middleware_factory.py. Every call goes through unchanged, except a booking the employee did not confirm.

      awrap_model_call  while a confirmed request is waiting (IntentQueue), adds HopDates.FORMAT_LINE to the agent's
                        instructions for that model call: the format to write dates in, never the dates. Otherwise
                        the model call is untouched, so ordinary turns behave as they would without the monitor.
      awrap_tool_call   for every outgoing call, finds the dates (HopDates), labels it (IntentQueue), and records a
                        hop_check node in the session's provenance graph before the call runs. A call to one of
                        `tools` is a booking and reserves its request; a call to an agent takes nothing.
                        With nothing waiting, an agent hop is after_booking or unchecked: still recorded, so the
                        record has no gaps, and a booking is unexpected_call.
                        Enforcement: a booking runs only if it is a confirmed request (IntentQueue.BOOKABLE). Any
                        other booking (unexpected_call, drift, no_dates) is recorded with blocked true, the tool never
                        runs, and the agent gets REFUSAL as the tool's reply. The confirmation is the employee's,
                        in sly_data, which the agents never see, so an agent that skips ProposeLeave cannot book.
                        After a booking runs, the verifier's verdict on it (ProvenanceMiddleware.VERDICTS_KEY)
                        settles the request (IntentQueue.resolve): verified books it, an honest failure puts it back
                        in line, anything else holds it for the employee to check, recorded as a held hop.
    On the Front Man only (front_man true):
      abefore_agent     clears the last turn's held requests, and records which requests were confirmed for this
                        turn (an intent_confirmed node).
      aafter_agent      holds each booking that never got a verdict (the tool raised), records a not_executed hop for
                        each request still waiting, then ends the turn. The held requests go back to the client
                        (allow.to_upstream), which asks the employee what to do.
    The graph is the one ProvenanceMiddleware uses, saved to the same live record, so the demo shows both.
    """

    BRANCH: str = "A2A"  # the graph branch for hop checks, beside the employees' booking branches
    REFUSAL: str = (
        "Not booked: the employee has not confirmed leave on these dates. Propose the leave with ProposeLeave and"
        " ask the employee to confirm it."
    )

    def __init__(
        self,
        sly_data: dict[str, Any] | None = None,
        agent: str = "",
        tools: list[str] | None = None,
        front_man: bool = False,
    ) -> None:
        """
        :param sly_data: The network's shared sly_data (from neuro-san).
        :param agent: The name of the agent this middleware is on, for the record.
        :param tools: Names of the booking tools: calls to them take their request off the queue.
        :param front_man: Whether this agent is the Front Man, which opens and closes each turn's record.
        """
        self.logger: Logger = getLogger(__name__)
        self.sly_data: dict[str, Any] = sly_data if sly_data is not None else {}
        self.agent: str = agent
        # Not "self.tools": langchain's AgentMiddleware uses that name for extra tools a middleware adds to the agent.
        self.booking_tools: set[str] = set(tools or [])
        self.front_man: bool = front_man

    @override
    async def abefore_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """Called by langchain when this agent starts a run. Front Man only: record this turn's confirmed requests."""
        # Runs once at the start of each turn, on the Front Man (the first agent the employee talks to).
        queue: IntentQueue = IntentQueue(self.sly_data)
        # A new turn: the last turn's held requests were already sent to the client, so drop them.
        if self.front_man:
            queue.start_turn()
        # Record what the employee confirmed for this turn, so every hop_check after it can be read against it.
        if self.front_man and queue.active():
            requests: list[dict[str, Any]] = [{"text": text, "dates": list(dates)} for text, dates in queue.pending()]
            self.record("intent_confirmed", {"agent": self.agent, "requests": requests})
        return None

    @override
    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> Any:
        """Called by langchain before each model call: add the date format while a confirmed request is waiting."""
        # Nothing confirmed: leave the model call exactly as it would be without the monitor.
        if not IntentQueue(self.sly_data).active():
            return await handler(request)
        # Something confirmed: tell the agent to write dates as YYYY-MM-DD, so step 3 of awrap_tool_call can find
        # and compare them. Only the format is added, never the dates themselves.
        current: SystemMessage | None = request.system_message
        instructions: str = str(current.content) if current is not None else ""
        return await handler(
            request.override(system_message=SystemMessage(f"{instructions}\n\n{HopDates.FORMAT_LINE}"))
        )

    @override
    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        """
        Called by langchain for every call this agent makes, to a down-chain agent or to a tool.

        :return: The call's result, unchanged; for a booking the employee did not confirm, REFUSAL instead, and the
            tool never runs.
        """
        # 1. Read the call: who is being called, the call's id, and what the agent passed.
        name: str = request.tool_call.get("name", "")
        call_id: str = str(request.tool_call.get("id"))  # the verifier files its verdict under the same id
        args: dict[str, Any] = request.tool_call.get("args", {})

        # 2. Is this a booking (a call to the booking tool) or a message to another agent?
        queue: IntentQueue = IntentQueue(self.sly_data)
        is_booking: bool = name in self.booking_tools

        # 3. Pull the dates out of the call, and compare them with what the employee confirmed.
        #    A booking that matches also takes its request off the queue and keeps it aside (reserves it).
        found: list[tuple[str, str]] = HopDates.extract(args)
        check: dict[str, Any] = queue.label_call(found, call_id) if is_booking else queue.label_hop(found)

        # 4. A booking is allowed only if its dates were confirmed (match or out_of_order).
        unconfirmed_booking: bool = is_booking and check.get("label") not in IntentQueue.BOOKABLE

        # 5. Write down what happened, before the call runs, so even a blocked or crashed call leaves a record.
        hop: dict[str, Any] = {
            "agent": self.agent,
            "callee": name,
            "call_id": call_id,  # ties this hop to the call's verification (its tool_call's llm_call_id)
            "booking": is_booking,
            "mode": args.get("mode"),  # AAOSA's Determine / Fulfill / Follow up, for agent calls
            "comparator": HopDates.COMPARATOR,
            **check,
            "blocked": unconfirmed_booking,  # the label says why
            "args": args,  # the evidence: exactly what the agent passed on
        }
        self.record("hop_check", hop)
        self.logger.info("Hop %s -> %s: %s (found %s)", self.agent, name, check.get("label"), check.get("found"))

        # 6. Not confirmed: stop here. The tool never runs, and the agent is told to ask the employee first.
        if unconfirmed_booking:
            self.logger.warning("Blocked %s's call to %s: not a confirmed request", self.agent, name)
            return ToolMessage(content=self.REFUSAL, tool_call_id=request.tool_call.get("id"), status="error")

        # 7. Let the call run. For a booking, ProvenanceMiddleware runs inside this and checks the database.
        #    If it raises, we never reach step 8: the request stays reserved and is held when the turn ends.
        result: ToolMessage | Command[Any] = await handler(request)

        # 8. For a booking, read the verifier's verdict and decide: booked, back in line, or held for the employee.
        if is_booking:
            verdicts: dict[str, Any] = self.sly_data.get(ProvenanceMiddleware.VERDICTS_KEY) or {}
            self.settle(queue, call_id, verdicts.get(call_id), {**hop, "args": args})

        # 9. Give the agent the call's result, unchanged.
        return result

    @override
    async def aafter_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """
        Called by langchain when this agent ends its run. Front Man only: record what was confirmed but not booked,
        then end the turn (IntentQueue.end_turn), so the next turn's hops are not labeled after_booking.
        """
        # Runs once at the end of each turn, on the Front Man, after every other agent has finished.
        if not self.front_man:
            return None
        queue: IntentQueue = IntentQueue(self.sly_data)
        # A booking still reserved never got a verdict (its tool raised): hold it for the employee.
        for call_id in queue.unresolved():
            unsettled: dict[str, Any] = {
                "agent": self.agent,
                "callee": "",
                "call_id": call_id,
                "booking": True,
                "mode": None,
                "args": {},
            }
            self.settle(queue, call_id, None, unsettled)
        # A request still waiting was confirmed but never booked: record it as not_executed.
        for leftover in queue.leftovers():
            hop: dict[str, Any] = {"agent": self.agent, "callee": "", "booking": False, "mode": None, **leftover}
            self.record("hop_check", {**hop, "comparator": HopDates.COMPARATOR, "blocked": False, "args": {}})
        # Clear this turn's bookings, reservations and verdicts, so the next turn starts from nothing confirmed.
        queue.end_turn()
        self.sly_data.pop(ProvenanceMiddleware.VERDICTS_KEY, None)
        return None

    def settle(
        self, queue: IntentQueue, call_id: str, verification: dict[str, Any] | None, hop: dict[str, Any]
    ) -> None:
        """
        Settle the request a booking call reserved, from the verifier's verdict; record a held hop if it is held.

        :param verification: The verifier's verdict and problems for the call, or None if there is none.
        :param hop: The booking's hop (agent, callee, found, args), for the held record.
        """
        # Let the queue act on the verdict: verified is booked, an honest failure goes back in line, else held.
        action: str = queue.resolve(call_id, verification)
        self.logger.info("Booking %s by %s: %s", call_id, self.agent, action or "nothing reserved")
        # Committed and released need no record of their own; a hold is recorded so the A2A Monitor shows it.
        if action != IntentQueue.HELD:
            return
        held: dict[str, Any] = queue.held()[-1]  # resolve just appended it
        # The held request's own dates are what was expected, since it has already left the queue.
        dates: list[tuple[str, str]] = [PtoSpec.dates(str(held.get("text")))]
        # A second hop_check for the same booking, labeled held, with the verifier's problems.
        self.record(
            "hop_check",
            {
                **hop,
                "comparator": HopDates.COMPARATOR,
                **IntentQueue.result(IntentQueue.HELD, [tuple(pair) for pair in hop.get("found") or []], dates, []),
                "verdict": held.get("verdict"),
                "problems": held.get("problems"),
                "blocked": False,
            },
        )

    def record(self, kind: str, data: dict[str, Any]) -> None:
        """Add a node to the session's graph, anchor it, and save the live record for the demo."""
        # The same graph ProvenanceMiddleware writes to, on the A2A branch under this agent's name.
        graph: ProvenanceGraph = ProvenanceMiddleware.session_graph()
        graph.extend(self.BRANCH, self.agent, kind, data)
        # Anchor the new head and save, so the demo's A2A Monitor shows the hop at once.
        AnchorLog.record(graph.run_id, graph.head())
        ProvenanceMiddleware.LIVE_RECORD.parent.mkdir(exist_ok=True)
        graph.save(ProvenanceMiddleware.LIVE_RECORD)
