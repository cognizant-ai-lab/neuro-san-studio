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

import argparse
import asyncio
import json
import logging
import os
import sqlite3
import time
import webbrowser
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Any
from typing import AsyncIterator
from typing import Awaitable
from typing import Callable

import uvicorn
from fastapi import FastAPI
from fastapi import Request
from fastapi import Response
from fastapi import WebSocket
from fastapi import WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from apps.task_verification.agent_chat import AgentChat
from apps.task_verification.demo_snapshot import DemoSnapshot
from apps.task_verification.hr_database_editor import HrDatabaseEditor
from apps.task_verification.record_tamperer import RecordTamperer
from apps.task_verification.tamper_controls import TamperControls
from task_verification.pto_provenance.fault_switch import FaultSwitch
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.provenance_middleware import ProvenanceMiddleware
from task_verification.pto_provenance.session_switch import SessionSwitch


class VerifierApp:  # pylint: disable=too-many-instance-attributes  # each holds page state, documented in __init__
    """
    The PTO verification demo: the employee's chat with the agent and the verifier's view, on one page.

    Built only on packages the studio already installs: FastAPI and uvicorn (as nsflow, the studio UI, uses them),
    Jinja2 for the page, and a plain WebSocket for live updates. A separate process from the agent server: it reads
    the record the middleware saves, the anchor log and the HR database (read-only); it writes the fault file and,
    only when asked, a forged copy of the saved record. The chat goes to the server over HTTP, like the studio UI,
    so the agents never see this process.

    WebSocket /ws carries JSON messages {"event": name, "data": {...}}.
      From the page: chat {text, fresh}, new_chat, set_fault {fault}, tamper {mode},
                     edit_node {index, hash, data, mode}, restore, check_record,
                     edit_db {action: save|add|delete, request_id, fields}, restore_db, reset_demo.
      To the page:   state (DemoSnapshot, on every change), record_check (RecordCheck, only when asked),
                     agent_status, agent_message (each streamed message), answer, chat_error, notice, reset,
                     node_edited {index}, db_edited.
    The watcher polls the record and the database only to show them live; it never checks the record's integrity.
    Concurrency: everything runs on uvicorn's event loop. Blocking work (the chat, file and database reads) goes to
    threads with asyncio.to_thread; the chat thread hands each streamed message back to the loop.

    Usage, from the repo root, with the agent server running (see apps/task_verification/README.md):
        python -m apps.task_verification.verifier_app
    It listens on 127.0.0.1 only: the tamper events must not be reachable from other machines.
    """

    WATCH_SECONDS: float = 0.5
    STATUS_SECONDS: float = 10.0
    RECORD: Path = ProvenanceMiddleware.LIVE_RECORD
    HERE: Path = Path(__file__).parent
    TEMPLATES: Jinja2Templates = Jinja2Templates(directory=HERE / "templates")

    def __init__(self, chat: AgentChat) -> None:
        """:param chat: The conversation with the agent server."""
        self.logger: logging.Logger = logging.getLogger(self.__class__.__name__)
        self.chat: AgentChat = chat
        self.pages: set[WebSocket] = set()  # every open page
        self.last_state: str | None = None  # the state last pushed, as JSON, to push only changes
        self.record_error: str | None = None  # the last error reading the record, to log each one once
        # The latest agent_status and record_check events, sent again to each page that opens later.
        self.latest: dict[str, dict[str, Any]] = {"agent_status": {"status": "offline", "agents": []}}
        self.chat_task: asyncio.Task | None = None  # the turn in flight; one at a time

        self.api: FastAPI = FastAPI(lifespan=self.lifespan)
        self.api.add_api_route("/", self.index, response_class=HTMLResponse)
        self.api.add_api_websocket_route("/ws", self.connect)
        self.api.mount("/static", StaticFiles(directory=self.HERE / "static"), name="static")
        self.api.middleware("http")(self.no_cache)

    @asynccontextmanager
    async def lifespan(self, _api: FastAPI) -> AsyncIterator[None]:
        """Run the watcher for as long as the server runs."""
        watcher: asyncio.Task = asyncio.create_task(self.watch())
        yield
        watcher.cancel()

    async def index(self, request: Request) -> HTMLResponse:
        """:return: The page."""
        return self.TEMPLATES.TemplateResponse(request, "index.html")

    @staticmethod
    async def no_cache(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Never cache: the page must always load the current script and styles during a demo."""
        response: Response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    async def connect(self, websocket: WebSocket) -> None:
        """One open page: send it everything now, then handle its events until it closes."""
        await websocket.accept()
        self.pages.add(websocket)
        # The presenter's controls keep no state of their own (it is on disk and in self.latest), so one per page.
        controls: TamperControls = TamperControls(self.RECORD, self.latest, self.broadcast, self.push_state)
        handlers: dict[str, Callable[[dict[str, Any]], Awaitable[None]]] = {
            "chat": self.on_chat,
            "new_chat": self.on_new_chat,
            "set_fault": self.on_set_fault,
            "reset_demo": self.on_reset_demo,
            **controls.handlers(),
        }
        try:
            for event, data in self.latest.items():
                await websocket.send_json({"event": event, "data": data})
            self.last_state = None  # forces the next push to include this page
            await self.push_state()
            while True:
                message: dict[str, Any] = await websocket.receive_json()
                handler = handlers.get(message.get("event"))
                if handler is None:
                    await self.broadcast("notice", {"error": f"Unknown event {message.get('event')!r}."})
                    continue
                await handler(message.get("data") or {})
        except WebSocketDisconnect:
            pass  # the page was closed or reloaded
        except json.JSONDecodeError as error:
            self.logger.warning("Page sent a message that is not JSON: %s", error)
        finally:
            self.pages.discard(websocket)

    async def watch(self) -> None:
        """Background task: push the state on every change, and re-check the agent server now and then."""
        next_status: float = 0.0
        while True:
            await self.push_state()
            if time.monotonic() >= next_status:
                self.latest["agent_status"] = await asyncio.to_thread(self.chat.status)
                await self.broadcast("agent_status", self.latest.get("agent_status"))
                next_status = time.monotonic() + self.STATUS_SECONDS
            await asyncio.sleep(self.WATCH_SECONDS)

    async def push_state(self) -> None:
        """Push the snapshot if it changed since the last push."""
        state: dict[str, Any] | None = await asyncio.to_thread(self.build_state)
        if state is None:
            return
        text: str = json.dumps(state, default=str, sort_keys=True)
        if text != self.last_state:
            self.last_state = text
            await self.broadcast("state", state)

    def build_state(self) -> dict[str, Any] | None:
        """:return: The snapshot plus whether a forgery is on disk, or None if the record was half-written."""
        try:
            state: dict[str, Any] = self.read_snapshot(DemoSnapshot(self.RECORD))
        except (json.JSONDecodeError, sqlite3.OperationalError):
            return None  # caught the record or the database mid-write; the next tick reads it whole
        state["forged"] = RecordTamperer(self.RECORD).is_forged()
        state["db_edited"] = HrDatabaseEditor.is_edited()
        return state

    def read_snapshot(self, snapshot: DemoSnapshot) -> dict[str, Any]:
        """
        :return: The snapshot, or, if the record has a shape DemoSnapshot does not handle, the snapshot without it and
            the reason (record_error). Either way the page keeps updating and its Restore button keeps working: an
            error here would end the watcher and break every page's connection (both call push_state).
        :raises json.JSONDecodeError, sqlite3.OperationalError: If a file was read mid-write; ask again.
        """
        try:
            state: dict[str, Any] = snapshot.build()
            self.record_error = None
            return state
        except json.JSONDecodeError:
            raise  # half-written, not malformed (JSONDecodeError is a ValueError, caught below)
        except (AttributeError, TypeError, ValueError) as error:
            reason: str = f"{type(error).__name__}: {error}"
            if reason != self.record_error:  # the watcher asks twice a second: log each new error once, in full
                self.logger.exception("Cannot read the record %s", self.RECORD)
            self.record_error = reason
            return snapshot.unreadable(reason)

    async def on_chat(self, data: dict[str, Any]) -> None:
        """The employee sent a message: run the turn as its own task, so the page's other events keep working."""
        if self.chat_task is not None and not self.chat_task.done():
            await self.broadcast("notice", {"error": "Agent still answering."})
            return
        self.chat_task = asyncio.create_task(self.run_chat(str(data.get("text", "")), bool(data.get("fresh"))))

    async def run_chat(self, text: str, fresh: bool) -> None:
        """
        One turn with the agent: stream each message to the page, then the final answer.

        :param fresh: Start a new conversation first. The page's sample message sets it, so a repeated sample is a
            new request, not a follow-up the agent might answer from memory without calling the tool.
        """
        if fresh:
            await asyncio.to_thread(self.chat.reset)
        forward: Callable[[dict[str, Any]], None] = partial(self.forward_message, asyncio.get_running_loop())
        try:
            answer: str = await asyncio.to_thread(self.chat.send, text, forward)
        except ValueError as error:
            # neuro-san's message is a long debugging checklist: log it whole, show the page one line.
            self.logger.warning("Chat failed: %s", error)
            await self.broadcast("chat_error", {"error": f"no answer from {self.chat.address()}"})
            return
        await self.push_state()  # the page gets this turn's verdicts before the answer
        await self.broadcast("answer", {"text": answer})

    def forward_message(self, loop: asyncio.AbstractEventLoop, message: dict[str, Any]) -> None:
        """
        Called on the chat thread for each streamed message: hand it to the event loop to send to the page.

        :param message: Its origin (the chain of agents that produced it), type and text.
        """
        origin: list[str] = [step.get("tool") for step in message.get("origin") or [] if step.get("tool")]
        payload: dict[str, Any] = {"origin": origin, "type": message.get("type"), "text": message.get("text", "")}
        asyncio.run_coroutine_threadsafe(self.broadcast("agent_message", payload), loop)

    async def on_new_chat(self, _data: dict[str, Any]) -> None:
        """Start a new conversation (the record and the database are kept)."""
        await asyncio.to_thread(self.chat.reset)  # in a thread: it waits for a turn in flight to finish

    async def on_set_fault(self, data: dict[str, Any]) -> None:
        """Switch the fault the tool fakes from its next call on."""
        try:
            await asyncio.to_thread(FaultSwitch.set, str(data.get("fault", "")))
        except ValueError as error:
            await self.broadcast("notice", {"error": str(error)})
        await self.push_state()

    async def on_reset_demo(self, _data: dict[str, Any]) -> None:
        """Start the demo over: empty database, no fault, a fresh record in the agent server, a new conversation."""
        if self.chat_task is not None and not self.chat_task.done():
            await self.broadcast("notice", {"error": "Agent still answering."})
            return
        await asyncio.to_thread(self.reset_demo_state)
        await asyncio.to_thread(self.chat.reset)
        self.latest.pop("record_check", None)
        await self.broadcast("reset", {})
        await self.push_state()

    @classmethod
    def reset_demo_state(cls) -> None:
        """
        Back to a clean slate: an empty HR database, no fault, no saved record or forgery, and a new session id, so
        the agent server's middleware starts a fresh record on its next call (SessionSwitch). The anchor log is kept:
        it is append-only, and the old session's anchors belong in it.
        """
        HrDatabaseEditor.restore()  # drops the backup of hand edits...
        HrDatabase.reset()  # ...then empties the database
        FaultSwitch.set("none")
        RecordTamperer(cls.RECORD).restore()  # puts back a genuine record and drops the backup...
        cls.RECORD.unlink(missing_ok=True)  # ...then removes the record, so the page shows none until the next call
        SessionSwitch.start_new()

    async def broadcast(self, event: str, data: dict[str, Any]) -> None:
        """Send an event to every open page (a demo has one presenter, but a reload briefly makes two)."""
        for page in list(self.pages):
            try:
                await page.send_json({"event": event, "data": data})
            except (WebSocketDisconnect, RuntimeError):
                self.pages.discard(page)  # closed between the check and the send

    @staticmethod
    def main() -> None:
        """Reset the demo state (empty database, no fault, no old record), then serve the page until Ctrl+C."""
        parser = argparse.ArgumentParser(description="Serve the PTO verification demo page.")
        parser.add_argument("--port", type=int, default=5001, help="Port for this page (default 5001).")
        parser.add_argument("--agent-host", default=os.getenv("NEURO_SAN_SERVER_HOST", "localhost"))
        parser.add_argument("--agent-port", type=int, default=int(os.getenv("NEURO_SAN_SERVER_HTTP_PORT", "8080")))
        parser.add_argument("--no-browser", action="store_true", help="Do not open the page in a browser.")
        options: argparse.Namespace = parser.parse_args()
        logging.basicConfig(level=logging.INFO, format="%(message)s")

        VerifierApp.reset_demo_state()  # also tells a running agent server to start a fresh record
        app = VerifierApp(AgentChat(options.agent_host, options.agent_port))

        url: str = f"http://127.0.0.1:{options.port}/"
        app.logger.info(
            "Demo page on %s (agent server %s:%s). Ctrl+C to stop.", url, options.agent_host, options.agent_port
        )
        if not options.no_browser:
            webbrowser.open(url)
        uvicorn.run(app.api, host="127.0.0.1", port=options.port, log_level="warning")


if __name__ == "__main__":
    VerifierApp.main()
