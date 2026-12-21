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
import threading
import uuid
from logging import Logger
from logging import getLogger
from pathlib import Path
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import ClassVar
from typing import override

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command
from task_verification.pto_provenance.anchor_log import AnchorLog
from task_verification.pto_provenance.coded_tools.schedule_pto import SchedulePto
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.idempotency_context import IdempotencyContext
from task_verification.pto_provenance.provenance_graph import ProvenanceGraph
from task_verification.pto_provenance.pto_verifier import PtoVerifier
from task_verification.pto_provenance.session_switch import SessionSwitch


class ProvenanceMiddleware(AgentMiddleware):
    """
    Wraps each schedule-PTO call: gives it an idempotency key, records it in the provenance graph, checks the
    database afterwards and anchors the graph's newest hash in the anchor log.

    For each watched call, three nodes go on the employee's branch, all carrying the same key:
      tool_call     what the agent asked for
      tool_reply    what the tool told the agent
      verification  what the database shows (PtoVerifier), also linked to its tool_call
    The verdict is not given to the agent: the tool's reply goes back unchanged. It is also filed in sly_data, under
    VERDICTS_KEY and the call's id, which the agents never see: IntentMonitorMiddleware reads it to decide whether the
    confirmed request the call matched was booked.
    An exception inside the tool never reaches here: neuro-san turns it into an "Error: …" reply, verified like any
    honest error. An exception from the layers around the tool (langchain, another middleware) does: it is recorded
    as the call's reply and the graph is anchored and saved before it is passed on. No verification is written, so
    the call stays in graph.pending() (made, but never checked).
    Assumption (not yet checked in a real neuro-san run): the key set here reaches the tool through the ContextVar.
    If it does not, the tool's reply is "Error: No idempotency key…" and nothing is booked, so the failure shows.
    """

    LIVE_RECORD: Path = Path(__file__).parent / "runs" / "live_record.json"  # the newest graph, rewritten each call
    VERDICTS_KEY: str = "pto_verdicts"  # sly_data: each watched call's verification, by tool call id
    # The graph this middleware last used, and the session id (SessionSwitch's file) it was used under.
    # Class-wide, like the graph itself (ProvenanceGraph._active).
    _in_use: ClassVar[tuple[ProvenanceGraph, str | None] | None] = None
    # Guards _in_use, so two calls at once cannot both start a fresh graph (see session_graph).
    _session_lock: ClassVar[threading.Lock] = threading.Lock()
    # One lock for the whole process, like the graph it writes out (ProvenanceGraph.active() is shared by every call).
    # A threading lock, not an asyncio one: neuro-san runs sessions on several event loops, each on its own thread,
    # and an asyncio.Lock works within one loop only.
    WRITE_LOCK: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, tools: list[str] | None = None, sly_data: dict[str, Any] | None = None) -> None:
        """
        :param tools: Names of the tools to watch (from the network's HOCON). Other calls pass straight through.
        :param sly_data: The network's sly_data, when the HOCON asks for it ("sly_data": true). Its signed-in employee
            is the one each call books for (SchedulePto.request); without it, the agent's employee_id argument is.
        """
        self.logger: Logger = getLogger(__name__)
        self.sly_data: dict[str, Any] = sly_data if sly_data is not None else {}
        # Not "self.tools": langchain's AgentMiddleware uses that name for extra tools a middleware adds to the agent.
        self.watched_tools: set[str] = set(tools or [])

    @override
    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        """
        Called by langchain for every tool call the agent makes.

        :param request: The agent's tool call.
        :param handler: Runs the tool.
        :return: The tool's result, unchanged.
        """
        # 1. Not a tool we watch: run it and record nothing.
        name: str = request.tool_call.get("name", "")
        if name not in self.watched_tools:
            return await handler(request)

        # 2. Work out where this call goes in the graph, and give it a key the agent never sees.
        graph: ProvenanceGraph = self.session_graph()
        agent_args: dict[str, Any] = request.tool_call.get("args", {})  # what the agent asked for
        # What the tool will book: the signed-in employee if any, cleaned like the tool cleans it.
        args: dict[str, Any] = SchedulePto.request(agent_args, self.sly_data)
        user: str = args.get("employee_id", "")  # the branch
        key: str = str(uuid.uuid4())  # random, made here, so the agent cannot choose or reuse one

        # 3. Record the request before running anything, so a crash still leaves a trace that a call was made.
        call_data: dict[str, Any] = {
            "idempotency_key": key,
            "args": args,
            "agent_args": agent_args,
            "llm_call_id": request.tool_call.get("id"),
        }
        call: str = graph.extend(user, name, "tool_call", call_data)

        # 4. Hand the key to the tool and run it. "finally" clears the key even if the tool raises,
        #    so it cannot leak into the next call.
        token = IdempotencyContext.KEY.set(key)
        try:
            result: ToolMessage | Command[Any] = await handler(request)
        except Exception as error:
            # Not handled here: recorded, then raised again unchanged. Without this, the graph would end at a
            # tool_call that was never anchored or saved, and an untouched record would fail its own check.
            graph.extend(
                user, name, "tool_reply", {"idempotency_key": key, "raised": f"{type(error).__name__}: {error}"}
            )
            await asyncio.to_thread(self.persist, graph)
            raise
        finally:
            IdempotencyContext.KEY.reset(token)

        # 5. Record what the tool told the agent, as text.
        #    isinstance because langchain returns one of two unrelated types here (as in tool_policy_guard.py).
        reply: str = str(result.content) if isinstance(result, ToolMessage) else str(result)
        graph.extend(user, name, "tool_reply", {"idempotency_key": key, "reply": reply})

        # 6. Check the database (read-only): this call's rows, and any earlier bookings they double-book.
        verification: dict[str, Any] = await self.check_database(args, reply, key)

        # 7. Record the verdict, linked back to the call it checked, then anchor the graph's newest hash outside it.
        graph.extend(user, name, "verification", verification, also=[call])
        self.file_verdict(str(request.tool_call.get("id")), verification)
        # The file writes run on a worker thread, so they do not block the event loop.
        await asyncio.to_thread(self.persist, graph)
        self.logger.info("PTO call %s: %s %s", key, verification.get("verdict"), verification.get("problems"))

        # 8. Give the agent the tool's result untouched: the verdict is for the record, not for the agent.
        return result

    def file_verdict(self, call_id: str, verification: dict[str, Any]) -> None:
        """File the verdict in sly_data by the agent's call id, for the intent monitor; the agent never sees it."""
        # Only the verdict and problems: the rows and overlaps stay in the graph, not in sly_data.
        verdicts: dict[str, Any] = self.sly_data.setdefault(self.VERDICTS_KEY, {})
        verdicts[call_id] = {"verdict": verification.get("verdict"), "problems": verification.get("problems")}

    @classmethod
    def session_graph(cls) -> ProvenanceGraph:
        """
        :return: This session's graph. A runner starts one per session; in the studio UI nothing does, so the first
            watched call starts it. A demo can ask for a fresh one by changing the session file (SessionSwitch).

        A fresh graph starts only when the graph is the one this middleware used before and the session id has
        changed since. A graph someone else started (a runner calls ProvenanceGraph.reset()) is adopted as it is, so a
        session file left over from a demo cannot throw it away.
        Thread safety: the check and the reset are one step under _session_lock, so calls arriving together (the
        first after the server starts, or the first after a new session) all get the same graph.
        """
        with cls._session_lock:
            session: str | None = SessionSwitch.current()
            # Starts a graph on the first watched call after the server starts (no runner called reset()).
            graph: ProvenanceGraph = ProvenanceGraph.active_or_start()
            used_graph, used_session = cls._in_use or (None, None)
            if graph is used_graph and session != used_session:
                graph = ProvenanceGraph.reset()
            cls._in_use = (graph, session)
            return graph

    @staticmethod
    async def check_database(args: dict[str, Any], reply: str, key: str) -> dict[str, Any]:
        """
        Read the rows under this call's key and the earlier bookings they overlap (read-only connections), and
        judge them with PtoVerifier.

        :return: The verification node's data: the verdict, plus the rows and overlapping bookings it rests on, so
            the evidence for the verdict is covered by the graph's hashes.
        """
        # This call's rows, found by the key only it had, then any earlier booking those rows overlap.
        rows: list[dict[str, Any]] = await asyncio.to_thread(HrDatabase.requests_with_key, key)
        overlapping: list[dict[str, Any]] = await asyncio.to_thread(HrDatabase.overlapping_requests, rows, key)
        verdict: dict[str, Any] = PtoVerifier.check(args, reply, rows, overlapping)
        return {"idempotency_key": key, **verdict, "rows": rows, "overlapping": overlapping}

    @classmethod
    def persist(cls, graph: ProvenanceGraph) -> None:
        """
        Anchor the graph's newest hash, then save the whole graph, so a separate process (the terminal verifier) can
        read it. Runs on a worker thread (asyncio.to_thread), because both are blocking file writes.

        WRITE_LOCK lets one call at a time through, and each takes its snapshot inside it, so whoever writes last
        writes the newest graph. Without it, overlapping calls could finish out of order: an older anchor landing
        after a newer one would make an untouched record fail its own check.
        """
        with cls.WRITE_LOCK:
            head, record = graph.snapshot()  # head and JSON taken together, so the anchor matches the saved file
            AnchorLog.record(graph.run_id, head)
            cls.LIVE_RECORD.parent.mkdir(exist_ok=True)
            ProvenanceGraph.write_atomically(cls.LIVE_RECORD, record)
