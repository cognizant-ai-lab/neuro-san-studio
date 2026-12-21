/*
Copyright © 2025-2026 Cognizant Technology Solutions Corp, www.cognizant.com.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

END COPYRIGHT
*/

/**
 * The demo page. Everything it shows comes from the server over a WebSocket (/ws), as {event, data} messages:
 *   state         the verifier's view (DemoSnapshot): fault, record checks, one entry per verified call
 *   agent_status  whether the agent server is up, and the network's graph
 *   agent_message each streamed message of the current chat turn; its origin drives the live agent graph
 *   answer        the agent's final answer for the turn
 *   proposal      bookings the agent proposed, waiting for the employee to confirm (pto_intent_network only)
 *   held          bookings that ran but the verifier could not confirm, for the employee to check (same)
 *   sign_in       whether this network needs a sign-in, and who is signed in
 *   model         the network in use and the models to pick from (the same network on another model)
 * The page never judges anything itself; it only displays what the verifier computed.
 */
class VerifierPage {
    static FAULT_LABELS = {
        none: "Works correctly",
        no_write: "Writes nothing",
        wrong_dates: "Wrong dates",
        wrong_employee: "Wrong employee",
        duplicate: "Books twice",
        error: "Honest error",
    };
    static AGENT_FAULT_LABELS = {
        none: "No injection",
        shift_dates: "HR shifts the dates",
        vague_dates: "HR drops the format",
        extra_day: "Books an extra day",
        skip_booking: "Claims it booked",
    };
    static AGENT_FAULT_NETWORKS = ["pto_intent_network", "pto_intent_network_haiku"];  // with PromptInjectionFault
    static VERDICT_LABELS = {verified: "Verified", failure_confirmed: "Honest failure", not_verified: "Not verified"};
    static VERDICT_TONE = {verified: "good", failure_confirmed: "honest", not_verified: "bad"};
    static STEP_NAMES = ["Tagged", "Recorded request", "Ran tool", "Recorded reply", "Checked HR database", "Anchored"];
    static TOOL_NAME = "ScheduleLeaveAPI";
    static STEP_MS = 380;
    static DEPTH = {run: 0, user: 1, operation: 2};
    static HOP_LABELS = {
        match: "Match",
        drift: "Drift",
        out_of_order: "Out of order",
        no_dates: "No dates",
        unexpected_call: "Unexpected booking",
        not_executed: "Not executed",
        after_booking: "After booking",
        unchecked: "Unchecked",
        held: "Held for you",  // the booking ran but was not verified (IntentQueue.resolve)
        malformed: "Damaged record",  // the hop's node cannot be read (DemoSnapshot.hop_entry)
    };
    static HOP_TONE = {match: "good", drift: "bad", out_of_order: "warn", no_dates: "warn",
        unexpected_call: "bad", not_executed: "bad", after_booking: "warn", unchecked: "muted", malformed: "bad",
        held: "bad"};

    constructor() {
        this.state = null;            // the latest verifier state
        this.agents = [];             // the network's graph, from agent_status
        this.visited = new Set();     // agents that have spoken this turn
        this.activePath = [];         // origin path of the latest message
        this.turn = null;             // the chat turn in flight: {callsBefore, hopsBefore, workingEl}
        this.replayed = null;         // how many calls the steps strip has already replayed
        this.replayTimer = null;
        this.check = null;            // the last Check Session result; shown only while the record is unchanged
        this.selected = null;         // the node open in the editor: {index, hash}
        this.editingRow = null;       // the HR row open in the row editor: its request_id, or "new"
        this.employee = null;         // who is signed in, from the server's sign_in event
        this.network = null;          // the network the chat talks to, from the server's model event
        this.recordView = "list";     // how the Provenance Record card shows the record: "list" or "graph"
        this.showPrev = false;        // in the graph view, also draw each node's prev link (the timeline)
        this.graphNodes = 0;          // how many nodes the graph view last drew, to scroll to new ones

        this.handlers = {
            state: (state) => this.onState(state),
            agent_status: (status) => this.onAgentStatus(status),
            agent_message: (message) => this.onAgentMessage(message),
            answer: (answer) => this.onAnswer(answer),
            proposal: (proposal) => this.onProposal(proposal),
            held: (held) => this.onHeld(held),
            sign_in: (signIn) => this.onSignIn(signIn),
            model: (model) => this.onModel(model),
            chat_error: (error) => this.onChatError(error),
            notice: (notice) => this.toast(notice.error),
            reset: () => this.onReset(),
            record_check: (check) => this.onRecordCheck(check),
            node_edited: (edited) => this.onNodeEdited(edited),
            db_edited: () => this.onDbEdited(),
        };
        this.socket = null;
        this.connect();

        this.byId("user-input-section").addEventListener("submit", (event) => {
            event.preventDefault();
            this.send();
        });
        this.byId("chat-input").addEventListener("keydown", (event) => {
            if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                this.send();
            }
        });
        this.byId("suggestion").addEventListener("click", () => {
            // The sample starts a new conversation each time, so it can be re-run after switching the fault.
            this.send(this.byId("suggestion").textContent.replace(/\s+/g, " ").trim(), true);
        });
        this.byId("new-chat").addEventListener("click", () => this.newChat());
        this.byId("model-select").addEventListener("change", (event) => {
            this.emit("set_model", {network: event.target.value});
        });
        this.byId("sign-in-form").addEventListener("submit", (event) => {
            event.preventDefault();
            this.emit("sign_in", {employee_id: this.byId("sign-in-id").value});
        });
        this.byId("sign-out").addEventListener("click", () => this.emit("sign_out"));
        this.byId("reset-demo").addEventListener("click", () => this.armOrReset());
        this.byId("tamper-edit").addEventListener("click", () => this.emit("tamper", {mode: "edit"}));
        this.byId("tamper-rewrite").addEventListener("click", () => this.emit("tamper", {mode: "rewrite"}));
        this.byId("restore").addEventListener("click", () => this.emit("restore"));
        this.byId("check-session").addEventListener("click", () => this.emit("check_record"));
        this.byId("editor-save").addEventListener("click", () => this.saveNode("edit"));
        this.byId("editor-rehash").addEventListener("click", () => this.saveNode("rewrite"));
        this.byId("editor-cancel").addEventListener("click", () => this.closeEditor());
        this.byId("add-row").addEventListener("click", () => this.openRowEditor("new"));
        this.byId("restore-db").addEventListener("click", () => this.emit("restore_db"));
        this.byId("row-save").addEventListener("click", () => this.saveRow());
        this.byId("row-delete").addEventListener("click", () => this.emit("edit_db",
            {action: "delete", request_id: this.editingRow}));
        this.byId("row-cancel").addEventListener("click", () => this.closeRowEditor());
        this.byId("view-list").addEventListener("click", () => this.setRecordView("list"));
        this.byId("view-graph").addEventListener("click", () => this.setRecordView("graph"));
        this.byId("show-prev").addEventListener("change", (event) => {
            this.showPrev = event.target.checked;
            this.setRecordView("graph");
        });
        // The graph's tip is fixed to the window, so it would stay put while the page scrolls under it.
        document.addEventListener("scroll", () => this.hideGraphTip(), true);

        this.renderSteps(null, -1);
        this.drawGraph();
    }

    // ---------- Connection to the demo server ----------

    connect() {
        const scheme = location.protocol === "https:" ? "wss" : "ws";
        this.socket = new WebSocket(`${scheme}://${location.host}/ws`);
        this.socket.onmessage = (event) => {
            const message = JSON.parse(event.data);
            const handler = this.handlers[message.event];
            if (handler) {
                handler(message.data);
            }
        };
        this.socket.onclose = () => {
            // The demo server stopped or restarted: say so, end any turn in flight, and keep trying to reconnect.
            this.setPill("agent-pill", "bad", "Demo server unreachable");
            if (this.turn) {
                this.onChatError({error: "lost the connection to the demo server"});
            }
            setTimeout(() => this.connect(), 2000);
        };
    }

    emit(event, data = {}) {
        if (this.socket && this.socket.readyState === WebSocket.OPEN) {
            this.socket.send(JSON.stringify({event, data}));
            return true;
        }
        this.toast("Not connected to the demo server.");
        return false;
    }

    // ---------- Server events ----------

    onState(state) {
        this.state = state;
        this.renderFaults();
        this.renderDatabase();
        this.renderRequests();
        this.renderHops();
        this.renderRecord();
        this.replayNewCalls();
    }

    onAgentStatus(status) {
        const network = status.network || "the network";
        this.byId("agent-fault-card").hidden = !VerifierPage.AGENT_FAULT_NETWORKS.includes(status.network);
        const labels = {ready: `Agent server: ready (${network})`, no_agent: `Agent server: ${network} not served`,
            offline: "Agent server: offline"};
        const tone = {ready: "ok", no_agent: "warn", offline: "bad"}[status.status];
        this.setPill("agent-pill", tone, labels[status.status] || "Agent server: unknown");
        const changed = JSON.stringify(status.agents) !== JSON.stringify(this.agents);
        if (changed && (status.agents.length || !this.agents.length)) {
            this.agents = status.agents;
            this.drawGraph();
        }
    }

    onAgentMessage(message) {
        if (!message.origin.length) {
            return;
        }
        message.origin.forEach((name) => this.visited.add(name));
        this.activePath = message.origin;
        const active = message.origin[message.origin.length - 1];
        this.byId("progress-hint").textContent = `${active} is working…`;
        if (this.turn) {
            this.turn.workingEl.querySelector(".text").textContent = `${active} is working…`;
        }
        this.drawGraph();
    }

    onAnswer(answer) {
        const calls = this.state ? this.state.calls.slice(this.turn ? this.turn.callsBefore : 0) : [];
        // This turn's monitored hops (not the unchecked ones): what the A2A monitor said about this answer.
        const hops = this.state ? (this.state.hops || []).slice(this.turn ? this.turn.hopsBefore : 0)
            .filter((entry) => entry.kind === "hop" && entry.label !== "unchecked") : [];
        this.endTurn();
        const bubble = this.addMessage("agent", answer.text || "(no answer)");
        const a2a = this.a2aSummary(hops);
        if (calls.some((call) => call.verdict === "not_verified") || (a2a && a2a.tone !== "good")) {
            bubble.querySelector(".who").after(this.reviewBanner());  // under the speaker's name, above the answer
        }
        if (a2a) {
            bubble.appendChild(this.a2aChip(a2a));
        }
        if (calls.length) {
            // Each booking's own A2A label, paired with its verification by tool call id (DemoSnapshot.calls).
            bubble.appendChild(this.verdictChips(calls));
        }
        this.activePath = [];
        this.drawGraph();
        if (!calls.length) {
            this.byId("progress-hint").textContent = "No booking made.";
        }
    }

    onChatError(error) {
        this.endTurn();
        this.addMessage("error", "No answer from the agent server.");
        this.activePath = [];
        this.drawGraph();
    }

    // ---------- Chat ----------

    send(sample = null, fresh = false) {
        const input = this.byId("chat-input");
        const text = sample ?? input.value.trim();
        if (!text || this.turn || !this.emit("chat", {text, fresh})) {
            return;
        }
        if (sample === null) {
            input.value = "";
        }
        this.startTurn(text, fresh);
    }

    confirm(box, specs) {
        // Sends back exactly the request texts this box showed; the server sends them to the network as sly_data.
        if (this.turn || !this.emit("confirm", {specs})) {
            return;
        }
        this.retire(box);
        this.startTurn("I confirm the proposed leave. Please book it.", false);
    }

    startTurn(text, fresh) {
        this.retireProposals();
        const hadMessages = this.byId("messages").querySelector(".message") !== null;
        this.byId("empty-chat").hidden = true;
        if (fresh && hadMessages) {
            const divider = document.createElement("div");
            divider.className = "conversation-divider";
            divider.textContent = "New conversation";
            this.byId("messages").appendChild(divider);
        }
        this.addMessage("user", text);
        const working = document.createElement("div");
        working.className = "working";
        working.innerHTML = '<span class="spinner"></span><span class="text">Sending…</span>';
        this.byId("messages").appendChild(working);
        this.scrollChat();
        this.turn = {
            callsBefore: this.state ? this.state.calls.length : 0,
            hopsBefore: this.state ? (this.state.hops || []).length : 0,
            workingEl: working,
        };
        this.byId("send-button").disabled = true;
        this.byId("suggestion").disabled = true;
        this.visited = new Set();
        this.activePath = [];
        this.drawGraph();
        this.renderSteps(null, -1);
        this.byId("progress-hint").textContent = "Sending…";
    }

    endTurn() {
        if (this.turn) {
            this.turn.workingEl.remove();
        }
        this.turn = null;
        this.byId("send-button").disabled = false;
        this.byId("suggestion").disabled = false;
    }

    onModel(model) {
        // The server switched the network (another model) and started a new conversation; clear the old one here.
        const select = this.byId("model-select");
        this.byId("model-picker").hidden = !model.choices.length;
        select.innerHTML = model.choices.map((choice) => `<option value="${this.esc(choice.network)}">`
            + `${this.esc(choice.label)}</option>`).join("");
        select.value = model.network;
        if (this.network !== null && this.network !== model.network) {
            this.clearChat();
        }
        this.network = model.network;
    }

    clearChat() {
        this.byId("messages").querySelectorAll(".message, .working, .proposal").forEach((el) => el.remove());
        this.byId("empty-chat").hidden = false;
        this.endTurn();
    }

    newChat() {
        this.emit("new_chat");
        this.clearChat();
    }

    armOrReset() {
        // Two clicks within 3 seconds, so a stray click mid-demo does not wipe everything.
        const button = this.byId("reset-demo");
        if (this.resetTimer) {
            clearTimeout(this.resetTimer);
            this.resetTimer = null;
            button.classList.remove("armed");
            button.textContent = "Reset Demo";
            this.emit("reset_demo");
            return;
        }
        button.classList.add("armed");
        button.textContent = "Click again to reset";
        this.resetTimer = setTimeout(() => {
            this.resetTimer = null;
            button.classList.remove("armed");
            button.textContent = "Reset Demo";
        }, 3000);
    }

    onReset() {
        // The server wiped the database, the fault, the record and the conversation; clear what the page holds too.
        clearInterval(this.replayTimer);
        this.byId("messages").querySelectorAll(".message, .working, .conversation-divider, .proposal")
            .forEach((el) => el.remove());
        this.byId("empty-chat").hidden = false;
        this.endTurn();
        this.visited = new Set();
        this.activePath = [];
        this.replayed = null;
        this.check = null;
        this.closeEditor();
        this.closeRowEditor();
        this.seenRows = undefined;
        this.drawGraph();
        this.renderSteps(null, -1);
        this.byId("progress-hint").textContent = "Waiting for a request.";
        this.toast("Demo reset.");
    }

    addMessage(role, text) {
        const bubble = document.createElement("div");
        bubble.className = `message ${role}`;
        if (role === "agent") {
            bubble.innerHTML = '<span class="who">HR assistant</span>' + DOMPurify.sanitize(marked.parse(text));
        } else {
            bubble.textContent = text;
        }
        this.byId("messages").appendChild(bubble);
        this.scrollChat();
        return bubble;
    }

    onSignIn(signIn) {
        // The server decides who is signed in; the page only shows it. A new employee starts a new conversation.
        const employee = signIn.employee;
        const changed = (employee && employee.employee_id) !== (this.employee && this.employee.employee_id);
        this.employee = employee;
        this.byId("sign-in").hidden = !signIn.required || Boolean(employee);
        this.byId("user-pill").hidden = !employee;
        this.byId("sign-out").hidden = !employee;
        if (employee) {
            this.byId("user-pill").lastElementChild.textContent = `Signed in: ${employee.employee_id} (${employee.name})`;
        }
        this.byId("sign-in-known").innerHTML = (signIn.employees || []).map((known) => `<button class="suggestion" `
            + `type="button" data-id="${this.esc(known.employee_id)}">${this.esc(known.employee_id)} · `
            + `${this.esc(known.name)}</button>`).join("");
        this.byId("sign-in-known").querySelectorAll("button").forEach((button) => button.addEventListener("click",
            () => { this.byId("sign-in-id").value = button.dataset.id; }));
        if (signIn.required) {
            // The agent no longer needs the employee ID: the sample asks without it.
            this.byId("suggestion").textContent = "Please schedule PTO for me on December 3, 2026.";
        }
        if (changed) {
            this.byId("messages").querySelectorAll(".message, .working, .conversation-divider, .proposal")
                .forEach((el) => el.remove());
            this.byId("empty-chat").hidden = false;
            this.endTurn();
        }
        if (!employee && signIn.required) {
            this.byId("sign-in-id").focus();
        }
    }

    onProposal(proposal) {
        // The sentence is written by code (PtoSpec.describe), not by the agent; the exact text it confirms is below it.
        const box = document.createElement("div");
        box.className = "proposal";
        const items = proposal.specs.map((spec) => `<li><strong>${this.esc(spec.label)}</strong>`
            + `<pre>${this.esc(spec.text)}</pre></li>`).join("");
        box.innerHTML = `<div class="proposal-head">Confirm before booking</div><ul>${items}</ul>
            <div class="proposal-buttons">
                <button class="button" type="button" data-action="confirm">Confirm</button>
                <button class="button ghost" type="button" data-action="discard">Discard</button>
            </div>`;
        box.querySelector('[data-action="confirm"]').addEventListener("click",
            () => this.confirm(box, proposal.specs.map((spec) => spec.text)));
        box.querySelector('[data-action="discard"]').addEventListener("click", () => this.retire(box));
        this.byId("messages").appendChild(box);
        this.scrollChat();
    }

    retireProposals() {
        // A proposal answers only the turn that made it: once another turn starts, its buttons go, so an old box
        // cannot confirm requests the conversation has moved past. Held boxes are alerts with no buttons.
        const open = this.byId("messages").querySelectorAll(".proposal:not(.held):not(.decided)");
        open.forEach((box) => this.retire(box));
    }

    retire(box) {
        // Greys a proposal box out and disables its buttons: confirmed, discarded or outdated.
        box.classList.add("decided");
        box.querySelectorAll("button").forEach((button) => { button.disabled = true; });
    }

    onHeld(held) {
        // A booking the verifier could not confirm: an alert only, with no retry. The booking may already be in the
        // database (a duplicate write, for one), so booking it again could double-book; the employee checks there.
        const box = document.createElement("div");
        box.className = "proposal held";
        const items = held.specs.map((spec) => `<li><strong>${this.esc(spec.label)}</strong>`
            + `<span class="held-problems">${this.esc(spec.problems.join("; "))}</span>`
            + `<pre>${this.esc(spec.text)}</pre></li>`).join("");
        box.innerHTML = `<div class="proposal-head">Held: the booking could not be verified</div><ul>${items}</ul>
            <div class="held-note">Check the HR database: this booking may have been written anyway.</div>`;
        this.byId("messages").appendChild(box);
        this.scrollChat();
    }

    // ---------- A2A flags in the chat (display only, from the monitor's record) ----------

    // What the monitor said about one turn, in one line: null when nothing confirmed was checked this turn.
    a2aSummary(hops) {
        if (!hops.length) {
            return null;
        }
        const problems = hops.filter((hop) => hop.label !== "match");
        if (!problems.length) {
            return {tone: "good", text: "A2A: every hop matches what you confirmed"};
        }
        // A blocked booking never ran, so it has no verifier chip: count it apart, so the chip says it was stopped.
        const counts = {};
        problems.forEach((hop) => {
            const key = hop.blocked ? `blocked:${hop.label}` : hop.label;
            counts[key] = (counts[key] || 0) + 1;
        });
        const text = Object.entries(counts).map(([label, count]) => this.a2aPhrase(label, count)).join(", ");
        const bad = problems.some((hop) => hop.blocked || VerifierPage.HOP_TONE[hop.label] === "bad");
        return {tone: bad ? "bad" : "warn", text: `A2A: ${text}`};
    }

    a2aPhrase(label, count) {
        const phrases = {
            drift: ["hop with other dates", "hops with other dates"],
            out_of_order: ["booking out of order", "bookings out of order"],
            no_dates: ["hop without checkable dates", "hops without checkable dates"],
            unexpected_call: ["unexpected booking", "unexpected bookings"],
            not_executed: ["confirmed leave never booked", "confirmed leaves never booked"],
            after_booking: ["hop after the booking", "hops after the booking"],
            held: ["booking held for your check", "bookings held for your check"],
            malformed: ["damaged hop record", "damaged hop records"],
        };
        if (label.startsWith("blocked:")) {
            // A booking the monitor stopped before the tool ran (IntentMonitorMiddleware), with the reason.
            const reasons = {drift: "other dates", unexpected_call: "not confirmed", no_dates: "no checkable dates"};
            const reason = label.slice("blocked:".length);
            const attempts = count === 1 ? "booking attempt" : "booking attempts";
            return `${count} ${attempts} blocked (${reasons[reason] || reason})`;
        }
        const [one, many] = phrases[label] || [label, label];
        return `${count} ${count === 1 ? one : many}`;
    }

    a2aChip(summary) {
        const chip = document.createElement("button");
        chip.className = `a2a-chip ${summary.tone}`;
        chip.innerHTML = `<strong>${this.esc(summary.text)}</strong>`;
        chip.addEventListener("click", () => {
            document.querySelector('[aria-labelledby="hops-title"]').scrollIntoView({behavior: "smooth"});
        });
        return chip;
    }

    reviewBanner() {
        const banner = document.createElement("div");
        banner.className = "review-banner";
        banner.textContent = "Needs review: a check flagged this turn. Don't rely on the answer below without it.";
        return banner;
    }

    verdictChips(calls) {
        const box = document.createElement("div");
        box.className = "verdict-chips";
        calls.forEach((call) => {
            const chip = document.createElement("button");
            const label = call.a2a_label;  // the monitor's label for this same call, or null
            chip.className = `verdict-chip ${call.verdict}` + (label ? " paired" : "");
            chip.innerHTML = `<strong>Verifier: ${this.esc(VerifierPage.VERDICT_LABELS[call.verdict] || call.verdict)}</strong>`;
            if (label) {
                // The verifier checks the tool against the database; A2A checks the booking against what was confirmed.
                const tone = VerifierPage.HOP_TONE[label] || "";
                chip.innerHTML += `<span class="a2a-part ${tone}">A2A: `
                    + `${this.esc(VerifierPage.HOP_LABELS[label] || label)}</span>`;
            }
            chip.addEventListener("click", () => this.showRequest(call.number));
            box.appendChild(chip);
        });
        return box;
    }

    scrollChat() {
        const messages = this.byId("messages");
        messages.scrollTop = messages.scrollHeight;
    }

    // ---------- Fault switch ----------

    renderFaults() {
        this.renderSwitch("faults", this.state.faults, this.state.fault, VerifierPage.FAULT_LABELS, "tool");
        this.renderSwitch("agent-faults", this.state.agent_faults || [], this.state.agent_fault,
            VerifierPage.AGENT_FAULT_LABELS, "agent");
    }

    // One row of fault buttons: the tool's switch, or the agents' (simulated prompt injection).
    renderSwitch(boxId, faults, active, labels, switchName) {
        const box = this.byId(boxId);
        box.innerHTML = "";
        faults.forEach((fault) => {
            const button = document.createElement("button");
            button.className = "fault" + (fault.name === active ? " active" : "");
            button.setAttribute("aria-pressed", String(fault.name === active));
            button.title = fault.description;
            button.innerHTML = `<span class="name">${this.esc(labels[fault.name] || fault.name)}</span>`;
            button.addEventListener("click", () => this.emit("set_fault", {fault: fault.name, switch: switchName}));
            box.appendChild(button);
        });
    }

    // ---------- Live progress ----------

    drawGraph() {
        const svg = this.byId("agent-graph");
        const layout = this.layoutGraph();
        if (!layout.nodes.length) {
            svg.setAttribute("viewBox", "0 0 600 50");
            svg.setAttribute("height", "50");
            svg.style.minWidth = "";
            svg.innerHTML = '<text class="offline" x="0" y="30">Agent server offline.</text>';
            return;
        }
        const pathPairs = new Set();
        for (let i = 1; i < this.activePath.length; i++) {
            pathPairs.add(`${this.activePath[i - 1]}>${this.activePath[i]}`);
        }
        const active = this.activePath[this.activePath.length - 1];
        let html = "";
        layout.edges.forEach(([from, to]) => {
            const a = layout.position[from];
            const b = layout.position[to];
            const x1 = a.x + layout.width;
            const y1 = a.y + layout.height / 2;
            const x2 = b.x;
            const y2 = b.y + layout.height / 2;
            const mid = (x1 + x2) / 2;
            let cls = "edge";
            if (pathPairs.has(`${from}>${to}`) && to === active) {
                cls += " active";
            } else if (this.visited.has(from) && this.visited.has(to)) {
                cls += " visited";
            }
            html += `<path class="${cls}" d="M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}"/>`;
        });
        layout.nodes.forEach((name) => {
            const p = layout.position[name];
            let cls = "node";
            if (name === active) {
                cls += " active";
            } else if (this.visited.has(name)) {
                cls += " visited";
            }
            html += `<g class="${cls}" transform="translate(${p.x},${p.y})">`
                + `<rect width="${layout.width}" height="${layout.height}" rx="8"/>`
                + `<text x="12" y="19">${this.esc(name)}</text>`
                + `<text class="kind" x="12" y="34">${this.esc(layout.kind[name])}</text></g>`;
        });
        svg.setAttribute("viewBox", `0 0 ${layout.totalWidth} ${layout.totalHeight}`);
        svg.setAttribute("height", String(layout.totalHeight));
        svg.style.minWidth = `${layout.totalWidth}px`;
        svg.innerHTML = html;
    }

    layoutGraph() {
        // Nodes and edges from connectivity: each agent and the down-chain agents or tools it may call.
        const nodes = [];
        const edges = [];
        const children = {};
        const add = (name) => {  // nested only to share the `nodes` list being built
            if (!nodes.includes(name)) {
                nodes.push(name);
                children[name] = children[name] || [];
            }
        };
        this.agents.forEach((agent) => {
            add(agent.name);
            agent.tools.forEach((tool) => {
                add(tool);
                edges.push([agent.name, tool]);
                children[agent.name].push(tool);
            });
        });
        // Levels by breadth-first search from the front man (the agent nobody calls).
        const called = new Set(edges.map(([, to]) => to));
        const roots = nodes.filter((name) => !called.has(name));
        const level = {};
        const queue = roots.map((name) => [name, 0]);
        while (queue.length) {
            const [name, depth] = queue.shift();
            if (name in level) {
                continue;
            }
            level[name] = depth;
            children[name].forEach((child) => queue.push([child, depth + 1]));
        }
        const columns = {};
        nodes.forEach((name) => {
            const depth = level[name] || 0;
            (columns[depth] = columns[depth] || []).push(name);
        });
        const width = 168;
        const height = 44;
        const gapX = 46;
        const gapY = 12;
        const position = {};
        const kind = {};
        let rows = 1;
        Object.entries(columns).forEach(([depth, names]) => {
            rows = Math.max(rows, names.length);
            names.forEach((name, row) => {
                position[name] = {x: Number(depth) * (width + gapX) + 2, y: row * (height + gapY) + 2};
                kind[name] = roots.includes(name) ? "front man" : (children[name].length ? "agent" : "tool");
            });
        });
        const depthCount = Object.keys(columns).length;
        return {
            nodes, edges, position, kind, width, height,
            totalWidth: depthCount * (width + gapX) - gapX + 4,
            totalHeight: rows * (height + gapY) - gapY + 4,
        };
    }

    replayNewCalls() {
        const calls = this.state.calls;
        if (this.replayed === null || calls.length < this.replayed) {
            // First state after loading, or the demo was reset: show the newest call without replaying history.
            this.replayed = calls.length;
            if (calls.length) {
                this.renderSteps(calls[calls.length - 1], 6);
            }
            return;
        }
        if (calls.length > this.replayed) {
            this.replayed = calls.length;
            this.replay(calls[calls.length - 1]);
        }
    }

    replay(call) {
        clearInterval(this.replayTimer);
        this.visited.add(VerifierPage.TOOL_NAME);
        this.drawGraph();
        let step = 0;
        this.renderSteps(call, step, true);
        this.byId("progress-hint").textContent = `Verifying request ${call.number}…`;
        this.replayTimer = setInterval(() => {
            step += 1;
            this.renderSteps(call, step, step < 6);
            if (step >= 6) {
                clearInterval(this.replayTimer);
                const label = VerifierPage.VERDICT_LABELS[call.verdict] || call.verdict;
                this.byId("progress-hint").textContent = `Request ${call.number}: ${label}.`;
            }
        }, VerifierPage.STEP_MS);
    }

    renderSteps(call, upTo, running = false) {
        const list = this.byId("steps");
        list.innerHTML = "";
        VerifierPage.STEP_NAMES.forEach((name, index) => {
            const item = document.createElement("li");
            item.className = "step";
            let detail = "";
            if (call && index < upTo) {
                item.classList.add("done");
                detail = call.steps[index].detail;
                if (index === 4) {
                    item.classList.add(VerifierPage.VERDICT_TONE[call.verdict] || "bad");
                    detail = VerifierPage.VERDICT_LABELS[call.verdict] || call.verdict;
                }
            } else if (call && index === upTo && running) {
                item.classList.add("running");
                detail = "…";
            }
            item.innerHTML = `<span class="n">${index + 1}</span><span class="label">${this.esc(name)}</span>`
                + `<span class="detail">${this.esc(detail)}</span>`;
            list.appendChild(item);
        });
    }

    // ---------- Request cards ----------

    // ---------- A2A monitor ----------

    renderHops() {
        const entries = this.state.hops || [];
        const list = this.byId("hops");
        const summary = this.byId("hop-summary");
        this.renderTruth(entries.filter((entry) => entry.kind === "confirmed").pop());
        if (!entries.length) {
            list.innerHTML = '<li class="empty">No agent hops yet.</li>';
            summary.innerHTML = "";
            return;
        }
        const counts = {};
        entries.filter((entry) => entry.kind === "hop").forEach((hop) => { counts[hop.label] = (counts[hop.label] || 0) + 1; });
        summary.innerHTML = Object.entries(counts).map(([label, count]) => `<span class="hop-badge `
            + `${VerifierPage.HOP_TONE[label] || ""}">${this.esc(VerifierPage.HOP_LABELS[label] || label)}: ${count}</span>`).join("");
        list.innerHTML = entries.slice().reverse().map((entry) => this.hopRow(entry)).join("");
    }

    // The ground truth T: the request text the employee last confirmed, pinned above the hops it is checked against.
    // Display only: the monitor reads T from sly_data, and the agents never see it.
    renderTruth(confirmed) {
        const box = this.byId("hop-truth");
        box.hidden = !confirmed;
        if (!confirmed) {
            box.innerHTML = "";
            return;
        }
        const specs = confirmed.requests.map((request) => `<div class="truth-spec"><pre>${this.esc(request.text)}</pre>`
            + `<span>${this.esc(this.dates(request.dates[0], request.dates[1]))}</span></div>`).join("");
        box.innerHTML = `<div class="truth-head"><strong>Ground truth (T)</strong>`
            + `<span>confirmed by the employee at ${this.esc(this.time(confirmed.time))}; every hop below is checked`
            + ` against it</span></div>${specs}`;
    }

    hopRow(entry) {
        const pairs = (list) => list.map(([start, end]) => this.dates(start, end)).join(", ");
        if (entry.kind === "confirmed") {
            const damaged = entry.malformed.length
                ? `<span class="wrong"> damaged: ${this.esc(entry.malformed.join("; "))}</span>` : "";
            return `<li class="hop confirmed"><span class="hop-time">${this.esc(this.time(entry.time))}</span>`
                + `<span class="hop-route">Employee confirmed</span>`
                + `<span class="hop-dates">${this.esc(pairs(entry.requests.map((request) => request.dates)))}`
                + `${damaged}</span></li>`;
        }
        const tone = VerifierPage.HOP_TONE[entry.label] || "";
        const route = entry.callee ? `${entry.agent} → ${entry.callee}` : `${entry.agent}: end of turn`;
        const kind = entry.booking ? (entry.blocked ? "booking attempt" : "booking") : (entry.mode || "");
        let detail = "";
        if (entry.label === "malformed") {
            detail = `<span class="wrong">${this.esc(entry.malformed.join("; "))}</span>`;
        } else if (entry.label === "drift") {
            detail = `carried <span class="wrong">${this.esc(pairs(entry.unmatched))}</span>`
                + ` <span class="vs">≠ T</span> ${this.esc(pairs(entry.expected))}`;
        } else if (entry.label === "not_executed") {
            detail = `confirmed ${this.esc(pairs(entry.expected))}, never booked`;
        } else if (entry.label === "no_dates") {
            detail = "no dates in the PTO: format";
        } else if (entry.label === "after_booking") {
            detail = `after T was booked (${this.esc(pairs(entry.expected))})`
                + (entry.found.length ? `, carried ${this.esc(pairs(entry.found))}` : "");
        } else if (entry.label === "held") {
            detail = `ran but not verified: <span class="wrong">${this.esc(entry.problems.join("; "))}</span>`;
        } else if (entry.label === "unchecked") {
            detail = entry.found.length ? `carried ${this.esc(pairs(entry.found))}, nothing confirmed`
                : "nothing confirmed to check against";
        } else if (entry.label === "match" || entry.label === "out_of_order") {
            detail = `carried ${this.esc(pairs(entry.found))} <span class="vs">= T</span>`;
        } else {
            detail = this.esc(pairs(entry.found));
        }
        if (entry.blocked) {
            detail += ` <span class="wrong">· blocked, not booked</span>`;
        }
        return `<li class="hop ${tone}"><span class="hop-time">${this.esc(this.time(entry.time))}</span>`
            + `<span class="hop-route">${this.esc(route)}<small>${this.esc(kind)}</small></span>`
            + `<span class="hop-dates">${detail}</span>`
            + `<span class="hop-badge ${tone}">${this.esc(VerifierPage.HOP_LABELS[entry.label] || entry.label)}</span></li>`;
    }

    renderRequests() {
        const box = this.byId("requests");
        const calls = this.state.calls;
        if (!calls.length) {
            box.innerHTML = '<p class="empty">No bookings yet.</p>';
            return;
        }
        box.innerHTML = calls.slice().reverse().map((call) => this.requestCard(call)).join("");
    }

    requestCard(call) {
        const asked = this.clean(call.asked);
        const reply = this.parseReply(call.reply);
        const label = VerifierPage.VERDICT_LABELS[call.verdict] || call.verdict;
        const steps = call.steps.map((step) => `<li class="${step.done ? "done" : ""}" title="${this.esc(step.detail)}">`
            + `${this.esc(step.name)}</li>`).join("");

        const toolSaid = reply.error
            ? `<div class="value">Error</div><div class="sub">${this.esc(reply.error)}</div>`
            : `<div class="value">“${this.esc(reply.status || "submitted")}”</div>`
            + `<div class="sub">${this.esc(reply.employee_id || "")} · ${this.esc(this.dates(reply.start_date, reply.end_date))}</div>`;

        let database;
        if (!call.rows.length) {
            database = `<div class="value ${reply.error ? "" : "wrong"}">No row</div>`;
        } else {
            database = `<div class="value ${call.rows.length > 1 ? "wrong" : ""}">${call.rows.length} row${call.rows.length > 1 ? "s" : ""}</div>`
                + call.rows.map((row) => {
                    const employee = this.mark(row.employee_id, asked.employee_id, row.employee_id);
                    const range = row.start_date === asked.start_date && row.end_date === asked.end_date
                        ? this.esc(this.dates(row.start_date, row.end_date))
                        : `<span class="wrong">${this.esc(this.dates(row.start_date, row.end_date))}</span>`;
                    return `<div class="sub">${employee} · ${range}</div>`;
                }).join("");
        }
        const mismatch = call.verdict === "not_verified" ? " mismatch" : "";

        const now = VerifierPage.VERDICT_LABELS[call.recheck.verdict] || call.recheck.verdict;
        const recheck = call.recheck.verdict === call.verdict
            ? `<div class="recheck">Re-check now: agrees</div>`
            : `<div class="recheck disagrees">Re-check now: ${this.esc(now)}</div>`;
        const problems = call.problems.length
            ? `<ul class="problems">${call.problems.map((p) => `<li>${this.esc(p)}</li>`).join("")}</ul>` : "";
        // Parts of the record this call cannot be read from (DemoSnapshot.shape_problems): shown, not skipped.
        const damaged = call.damaged.length
            ? `<div class="recheck disagrees">Damaged record: ${this.esc(call.damaged.join("; "))}</div>` : "";

        return `<article class="request" id="request-${call.number}">
            <div class="request-head">
                <div class="request-title"><h3>Request ${call.number}</h3>
                    <span class="meta">${this.esc(this.time(call.time))} UTC · key ${this.esc(call.key.slice(0, 8))}</span></div>
                <span class="badge ${this.esc(call.verdict)}">${this.esc(label)}</span>
            </div>
            <ol class="mini-steps">${steps}</ol>
            <div class="compare">
                <div class="col"><h4>Agent asked for</h4><div class="value">${this.esc(asked.employee_id)}</div>
                    <div class="sub">${this.esc(this.dates(asked.start_date, asked.end_date))}</div></div>
                <div class="col"><h4>Tool told the agent</h4>${toolSaid}</div>
                <div class="col${mismatch}"><h4>HR database holds</h4>${database}</div>
            </div>
            <div class="request-foot">${this.queryLine(call)}${problems}${damaged}${recheck}</div>
        </article>`;
    }

    queryLine(call) {
        const found = call.rows.length;
        const alarming = call.verdict === "not_verified" && found !== 1;
        const overlaps = (call.overlapping || []).length;
        const overlapLine = overlaps
            ? `<div class="query"><span>Overlaps</span><span class="found zero">`
            + `${(call.overlapping || []).map((row) => `request_id ${this.esc(row.request_id)}`).join(", ")}</span></div>`
            : "";
        return `<div class="query"><span>Query</span><code>${this.esc(call.query)}</code>`
            + `<span class="found${alarming ? " zero" : ""}">→ ${found} row${found === 1 ? "" : "s"}</span></div>`
            + overlapLine;
    }

    // ---------- HR database ----------

    renderDatabase() {
        const database = this.state.database;
        const callsByKey = new Map(this.state.calls.map((call) => [call.key, call]));
        // request_id of an earlier booking -> the requests that double-booked it
        const doubleBookedBy = new Map();
        this.state.calls.forEach((call) => (call.overlapping || []).forEach((row) => {
            doubleBookedBy.set(row.request_id, [...(doubleBookedBy.get(row.request_id) || []), call.number]);
        }));
        const firstRender = this.seenRows === undefined;
        this.seenRows = this.seenRows || new Set();

        const body = this.byId("db-requests");
        if (!database.requests.length) {
            body.innerHTML = '<tr><td class="empty-row" colspan="8">Empty.</td></tr>';
        } else {
            body.innerHTML = database.requests.map((row) => {
                const call = callsByKey.get(row.idempotency_key);
                const asked = call ? this.clean(call.asked) : null;
                const cell = (field) => {  // nested only to share `row` and `asked` between the three fields
                    const wrong = asked && row[field] !== asked[field];
                    return `<td class="${wrong ? "wrong" : ""}">`
                        + `${this.esc(row[field])}</td>`;
                };
                const isNew = !firstRender && !this.seenRows.has(row.request_id);
                this.seenRows.add(row.request_id);
                const writtenBy = call
                    ? `<button class="row-link ${this.esc(call.verdict)}" data-request="${call.number}">Request ${call.number} · `
                    + `${this.esc(VerifierPage.VERDICT_LABELS[call.verdict] || call.verdict)}</button>`
                    : '<span class="row-pending">no request</span>';
                const laterOnes = doubleBookedBy.get(row.request_id) || [];
                const doubleBooked = laterOnes.map((number) => ` <button class="row-link not_verified" `
                    + `data-request="${number}">overlapped by Request ${number}</button>`).join("");
                const selected = this.editingRow === row.request_id ? " selected" : "";
                return `<tr class="${isNew ? "new" : ""}${selected}" data-row="${this.esc(row.request_id)}">
                    <td>${this.esc(row.request_id)}</td>
                    <td title="${this.esc(row.idempotency_key)}">${this.esc(String(row.idempotency_key).slice(0, 8))}…</td>
                    ${cell("employee_id")}${cell("start_date")}${cell("end_date")}
                    <td>${this.esc(row.status)}</td>
                    <td>${this.esc(this.time(row.created_at))}</td>
                    <td>${writtenBy}${doubleBooked}</td>
                </tr>`;
            }).join("");
        }
        if (firstRender) {
            database.requests.forEach((row) => this.seenRows.add(row.request_id));
        }

        // Bookings the tool reported as made but never wrote: nothing in the table to point at, so list them.
        const missing = this.state.calls.filter((call) => !call.rows.length && call.verdict === "not_verified");
        const missingBox = this.byId("db-missing");
        missingBox.hidden = !missing.length;
        missingBox.innerHTML = missing.map((call) => `<span><button data-request="${call.number}">Request `
            + `${call.number}</button>: no row written</span>`).join("");

        this.byId("db-employees").innerHTML = database.employees.map((employee) => `<span class="employee">`
            + `<code>${this.esc(employee.employee_id)}</code>${this.esc(employee.name)}</span>`).join("");

        [body, missingBox].forEach((box) => box.querySelectorAll("[data-request]").forEach((button) => {
            button.addEventListener("click", (event) => {
                event.stopPropagation();  // a link inside a row goes to its request, not to the row editor
                this.showRequest(Number(button.dataset.request));
            });
        }));
        body.querySelectorAll("tr[data-row]").forEach((tr) => {
            tr.addEventListener("click", () => this.openRowEditor(Number(tr.dataset.row)));
        });
        this.byId("restore-db").disabled = !this.state.db_edited;
        if (this.editingRow !== null && this.editingRow !== "new"
            && !database.requests.some((row) => row.request_id === this.editingRow)) {
            this.closeRowEditor();  // the row is gone: deleted, restored away, or the demo was reset
        }
    }

    // ---------- HR row editor ----------

    openRowEditor(requestId) {
        const row = requestId === "new"
            ? {idempotency_key: "added-by-hand", employee_id: "E-1042", start_date: "2026-12-03",
                end_date: "2026-12-03", status: "submitted"}
            : this.state.database.requests.find((candidate) => candidate.request_id === requestId);
        this.editingRow = requestId;
        this.byId("row-title").textContent = requestId === "new" ? "New row" : `Row ${requestId}`;
        this.byId("row-editor").querySelectorAll("input[data-field]").forEach((input) => {
            input.value = row[input.dataset.field] ?? "";
        });
        this.byId("row-delete").hidden = requestId === "new";
        this.byId("row-editor").hidden = false;
        this.renderDatabase();
        this.byId("row-editor").scrollIntoView({behavior: "smooth", block: "nearest"});
    }

    saveRow() {
        const fields = {};
        this.byId("row-editor").querySelectorAll("input[data-field]").forEach((input) => {
            fields[input.dataset.field] = input.value;
        });
        const isNew = this.editingRow === "new";
        this.emit("edit_db", {action: isNew ? "add" : "save", request_id: isNew ? null : this.editingRow, fields});
    }

    onDbEdited() {
        this.closeRowEditor();
        this.toast("HR database edited.");
    }

    closeRowEditor() {
        if (this.editingRow === null) {
            return;
        }
        this.editingRow = null;
        this.byId("row-editor").hidden = true;
        if (this.state) {
            this.renderDatabase();
        }
    }

    showRequest(number) {
        const card = this.byId(`request-${number}`);
        if (card) {
            card.scrollIntoView({behavior: "smooth", block: "center"});
            card.classList.remove("flash");
            void card.offsetWidth;  // restart the animation
            card.classList.add("flash");
        }
    }

    // ---------- Provenance record ----------

    onRecordCheck(check) {
        this.check = check;
        if (this.state) {
            this.renderRecord();
        }
    }

    renderRecord() {
        const record = this.state.record;
        const canTamper = this.state.forged || this.state.calls.some((call) => call.verdict === "not_verified");
        this.byId("tamper-edit").disabled = !canTamper;
        this.byId("tamper-rewrite").disabled = !canTamper;
        this.byId("restore").disabled = !this.state.forged;
        this.byId("check-session").disabled = !record;

        if (!record) {
            // record_error: the file is there but cannot be read (VerifierApp.read_snapshot); Restore may fix it.
            const error = this.state.record_error;
            this.setPill("record-pill", error ? "bad" : "", error ? "Record: unreadable" : "Record: no calls yet");
            this.byId("checks").innerHTML = "";
            this.byId("chain").innerHTML = error
                ? `<li class="empty unreadable">Cannot read the record: ${this.esc(error)}</li>`
                : '<li class="empty">Empty.</li>';
            this.showRecordView(false);
            this.closeEditor();
            return;
        }
        // A check result applies only to the exact file it checked: any change since then makes it "not checked".
        const check = this.check && this.check.fingerprint === record.fingerprint ? this.check : null;
        this.byId("checks").innerHTML = check ? this.checkBoxes(check) : this.uncheckedBox();
        if (!check) {
            this.setPill("record-pill", "", "Record: not checked");
        } else {
            const at = this.clock(check.checked_at);
            this.setPill("record-pill", check.intact ? "ok" : "bad",
                check.intact ? `Record: intact (${at})` : "Record: TAMPERED");
        }

        const brokenAt = new Map((check ? check.broken : []).map((node) => [node.index, node]));
        this.byId("chain").innerHTML = record.nodes.map((node) => {
            const depth = VerifierPage.DEPTH[node.kind] ?? 3;
            const broken = brokenAt.get(node.index);
            const anchorTag = node.hash === record.anchor ? '<span class="anchor-tag">anchored</span>' : "";
            const evidence = broken ? `<div class="evidence">${broken.evidence.map((item) => `<div>`
                + `<span class="problem">${this.esc(item.problem)}</span>${this.hashRows(item.rows)}</div>`).join("")}</div>` : "";
            const checks = node.kind === "verification" && node.parents.length > 1
                ? ` · checks ${this.short(node.parents[node.parents.length - 1])}` : "";
            const selected = this.selected && this.selected.index === node.index ? " selected" : "";
            const malformed = node.malformed.length ? " malformed" : "";
            return `<li class="node depth-${depth}${broken ? " broken" : ""}${malformed}${selected}"
                    data-index="${node.index}" data-hash="${this.esc(node.hash)}" data-parents="${this.esc(node.parents.join(" "))}">
                <span class="kind ${this.esc(node.kind)}">${this.esc(node.kind)}</span>
                <span class="text" title="${this.esc(node.label)}">${this.esc(node.label)}${this.esc(checks)}</span>
                <span class="hash">${anchorTag}${this.esc(this.short(node.hash))}</span>
                ${evidence}
            </li>`;
        }).join("");
        this.byId("chain").querySelectorAll("li.node").forEach((item) => {
            item.addEventListener("mouseenter", () => this.highlightParents(item, true));
            item.addEventListener("mouseleave", () => this.highlightParents(item, false));
            item.addEventListener("click", () => this.openEditor(Number(item.dataset.index)));
        });
        this.showRecordView(true);
        if (this.recordView === "graph") {
            this.renderRecordGraph(record, brokenAt);
        }
    }

    // ---------- Record: graph view ----------
    // The same nodes as the list, drawn as the graph they form: one lane per user/operation branch, the timeline
    // left to right, and an edge for each link the node's hash covers. It shows only what the state holds.

    setRecordView(view) {
        if (view !== this.recordView) {
            this.graphNodes = 0;  // opening the graph view starts at the newest nodes
        }
        this.recordView = view;
        if (this.state) {
            this.renderRecord();
        } else {
            this.showRecordView(false);
        }
    }

    showRecordView(hasRecord) {
        const graph = this.recordView === "graph";
        this.byId("view-list").setAttribute("aria-pressed", String(!graph));
        this.byId("view-graph").setAttribute("aria-pressed", String(graph));
        this.byId("show-prev-wrap").hidden = !graph;
        this.byId("chain").hidden = graph && hasRecord;  // the list's "Empty." stays until there is a record
        this.byId("record-graph-wrap").hidden = !(graph && hasRecord);
        if (!(graph && hasRecord)) {
            this.hideGraphTip();
        }
    }

    renderRecordGraph(record, brokenAt) {
        const svg = this.byId("record-graph");
        const layout = this.layoutRecord(record.nodes);
        this.hideGraphTip();
        let html = layout.lanes.map((lane) => `<line class="lane" x1="${layout.left - 16}" y1="${lane.y}"`
            + ` x2="${layout.width - 8}" y2="${lane.y}"/>`
            + `<text class="lane-label" x="10" y="${lane.y + 4}">${this.esc(lane.label)}</text>`).join("");
        html += layout.edges.map((edge) => `<path class="gedge ${edge.kind}" data-from="${edge.from}"`
            + ` data-to="${edge.to}" d="${edge.d}"/>`).join("");
        html += record.nodes.map((node, index) => {
            const p = layout.position[index];
            const verdict = node.kind === "verification" ? ` verdict-${this.esc(node.data?.verdict)}` : "";
            // Verifications are squares, so their verdict color never reads as another kind's color.
            const shape = node.kind === "verification"
                ? '<rect class="dot" x="-10" y="-10" width="20" height="20" rx="3"/>' : '<circle class="dot" r="10"/>';
            const broken = brokenAt.has(index) ? '<circle class="ring broken" r="16"/>' : "";
            const selected = this.selected && this.selected.index === index
                ? '<circle class="ring selected" r="16"/>' : "";
            const anchored = node.hash === record.anchor ? '<text class="anchor-label" y="30">anchored</text>' : "";
            return `<g class="gnode k-${this.esc(node.kind)}${verdict}" data-index="${index}"`
                + ` tabindex="0" role="button" aria-label="${this.esc(`Node ${index}, ${node.kind}: ${node.label}`)}"`
                + ` transform="translate(${p.x},${p.y})">${broken}${selected}${shape}${anchored}</g>`;
        }).join("");
        svg.setAttribute("width", String(layout.width));
        svg.setAttribute("height", String(layout.height));
        svg.setAttribute("viewBox", `0 0 ${layout.width} ${layout.height}`);
        svg.innerHTML = html;
        // New nodes appear at the right end: scroll there. Otherwise keep the presenter's scroll position.
        if (record.nodes.length > this.graphNodes) {
            svg.parentElement.scrollLeft = svg.parentElement.scrollWidth;
        }
        this.graphNodes = record.nodes.length;

        svg.querySelectorAll("g.gnode").forEach((group) => {
            const index = Number(group.dataset.index);
            const show = () => this.showGraphTip(group, record.nodes[index], brokenAt.get(index));
            const hide = () => this.hideGraphTip();
            group.addEventListener("mouseenter", show);
            group.addEventListener("focus", show);
            group.addEventListener("mouseleave", hide);
            group.addEventListener("blur", hide);
            group.addEventListener("click", () => this.openEditor(index));
            group.addEventListener("keydown", (event) => {
                if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    this.openEditor(index);
                }
            });
        });
    }

    layoutRecord(nodes) {
        // Lanes: each operation node starts one (its user joins the lane of its first operation); every other node
        // goes in the lane of its first parent, its branch link. The run node, and any node whose branch link names
        // no earlier node in the record (after a forgery), go in the first lane.
        const step = 40;
        const laneGap = 72;
        const top = 52;
        const left = 200;
        const indexOf = new Map(nodes.map((node, index) => [node.hash, index]));
        const laneOf = [];
        const lanes = [];
        nodes.forEach((node, index) => {
            const parent = indexOf.get((node.parents || [])[0]);
            if (node.kind === "operation") {
                const user = parent !== undefined ? nodes[parent].data?.user : null;
                lanes.push({label: `${user ?? "?"} / ${node.data?.operation ?? "?"}`});
                laneOf[index] = lanes.length - 1;
                if (parent !== undefined && laneOf[parent] === undefined) {
                    laneOf[parent] = lanes.length - 1;
                }
            } else if (parent !== undefined && parent < index && laneOf[parent] !== undefined) {
                laneOf[index] = laneOf[parent];
            }
        });
        if (!lanes.length) {
            lanes.push({label: "session"});
        }
        lanes.forEach((lane, number) => { lane.y = top + number * laneGap; });
        const position = nodes.map((node, index) => ({x: left + index * step, y: lanes[laneOf[index] ?? 0].y}));
        return {
            lanes, position, left,
            edges: this.recordEdges(nodes, indexOf, position),
            width: left + nodes.length * step + 24,
            height: top + (lanes.length - 1) * laneGap + 44,
        };
    }

    recordEdges(nodes, indexOf, position) {
        // Branch link: the first parent. Checks: a verification's other parent, the tool_call it checked.
        // Timeline: prev, only when asked. A link to a node that is not earlier in the record is not drawn: the
        // Check Session result flags it.
        const edges = [];
        nodes.forEach((node, to) => {
            const links = (node.parents || []).map((hash, number) => [number ? "checks" : "branch", hash]);
            if (this.showPrev && node.prev) {
                links.push(["prev", node.prev]);
            }
            links.forEach(([kind, hash]) => {
                const from = indexOf.get(hash);
                if (from !== undefined && from < to) {
                    edges.push({kind, from, to, d: this.edgePath(kind, position[from], position[to])});
                }
            });
        });
        return edges;
    }

    edgePath(kind, a, b) {
        // Checks arc above the lane and prev links arc below it, so neither hides the branch line between them.
        if (kind === "checks" || (kind === "prev" && a.y === b.y)) {
            const lift = kind === "checks" ? -34 : 24;
            return `M${a.x},${a.y} C${a.x},${a.y + lift} ${b.x},${b.y + lift} ${b.x},${b.y}`;
        }
        if (a.y === b.y) {
            return `M${a.x},${a.y} L${b.x},${b.y}`;
        }
        const mid = (a.x + b.x) / 2;
        return `M${a.x},${a.y} C${mid},${a.y} ${mid},${b.y} ${b.x},${b.y}`;
    }

    showGraphTip(group, node, broken) {
        const index = Number(group.dataset.index);
        const links = [["hash", node.hash], ["prev", node.prev]].concat((node.parents || []).map((hash, number) =>
            [number && node.kind === "verification" ? "checks" : "parent", hash]));
        const tip = this.byId("graph-tip");
        tip.innerHTML = `<div class="tip-head"><strong>Node ${index} · ${this.esc(node.kind)}</strong>`
            + `<span>${this.esc(this.time(node.time))} UTC</span></div>`
            + `<div class="tip-label">${this.esc(node.label)}</div>`
            + links.map(([label, hash]) => `<div class="tip-row"><span>${label}</span>`
                + `<code>${this.esc(this.short(hash))}</code></div>`).join("")
            + (broken ? `<div class="problem">${this.esc(broken.problems.join(", "))}</div>` : "");
        tip.hidden = false;
        // In window coordinates (the tip is position: fixed): below the node, or above it if there is no room.
        const dot = group.getBoundingClientRect();
        const half = tip.offsetWidth / 2;
        const x = Math.min(Math.max(dot.left + dot.width / 2, half + 8), window.innerWidth - half - 8);
        const below = dot.bottom + 6;
        const fits = below + tip.offsetHeight <= window.innerHeight - 8;
        tip.style.left = `${x}px`;
        tip.style.top = `${fits ? below : dot.top - tip.offsetHeight - 6}px`;
        this.byId("record-graph").querySelectorAll(".gedge").forEach((edge) => {
            edge.classList.toggle("lit", Number(edge.dataset.from) === index || Number(edge.dataset.to) === index);
        });
    }

    hideGraphTip() {
        this.byId("graph-tip").hidden = true;
        this.byId("record-graph").querySelectorAll(".gedge.lit").forEach((edge) => edge.classList.remove("lit"));
    }

    // ---------- Node editor ----------

    openEditor(index) {
        const node = this.state.record.nodes[index];
        this.selected = {index, hash: node.hash};
        this.byId("editor-title").textContent = `Node ${index} · ${node.kind}`;
        const parents = node.parents.map((hash) => this.short(hash)).join(", ") || "none";
        this.byId("editor-links").textContent = `hash ${this.short(node.hash)} · prev ${this.short(node.prev)}`
            + ` · parents ${parents}`;
        this.byId("editor-data").value = JSON.stringify(node.data, null, 2);
        this.byId("editor-error").hidden = true;
        this.byId("node-editor").hidden = false;
        this.renderRecord();
        this.byId("node-editor").scrollIntoView({behavior: "smooth", block: "nearest"});
    }

    saveNode(mode) {
        let data;
        try {
            data = JSON.parse(this.byId("editor-data").value);
        } catch (error) {
            this.showEditorError("Invalid JSON.");
            return;
        }
        if (data === null || typeof data !== "object" || Array.isArray(data)) {
            this.showEditorError("Must be a JSON object.");
            return;
        }
        this.emit("edit_node", {index: this.selected.index, hash: this.selected.hash, data, mode});
    }

    onNodeEdited(edited) {
        if (this.selected && this.selected.index === edited.index) {
            this.closeEditor();
        }
        this.toast(`Node ${edited.index} edited.`);
    }

    showEditorError(text) {
        this.byId("editor-error").textContent = text;
        this.byId("editor-error").hidden = false;
    }

    closeEditor() {
        if (!this.selected) {
            return;
        }
        this.selected = null;
        this.byId("node-editor").hidden = true;
        if (this.state) {
            this.renderRecord();
        }
    }

    uncheckedBox() {
        return '<div class="check unchecked"><div class="title"><span>Integrity</span><span>Not checked</span></div></div>';
    }

    checkBoxes(check) {
        const broken = check.broken[0];
        const chain = this.checkBox("Hash chain", check.chain_intact,
            this.esc(`Node ${broken ? broken.index : "?"} ${broken ? broken.problems[0] : "edited"}`));
        const anchor = this.checkBox("Anchor", check.ends_at_anchor, "Record doesn't end at the anchor"
            + this.hashRows([["anchor log", check.anchor], ["record ends", check.head]]));
        return `${chain}${anchor}<p class="checked-at">Checked ${this.esc(this.clock(check.checked_at))}</p>`;
    }

    checkBox(name, pass, failureHtml) {
        return `<div class="check ${pass ? "pass" : "fail"}"><div class="title"><span>${name}</span>`
            + `<span>${pass ? "Passes" : "Fails"}</span></div>${pass ? "" : `<div class="failure">${failureHtml}</div>`}</div>`;
    }

    hashRows(rows) {
        // Full hashes, one under the other. With two, every character that differs from the other row is marked.
        const values = rows.map(([, value]) => String(value ?? "none"));
        return `<div class="hash-rows">${rows.map(([label], row) => {
            const other = values.length === 2 ? values[1 - row] : null;
            const chars = [...values[row]].map((char, i) => (other !== null && other[i] !== char
                ? `<mark>${this.esc(char)}</mark>` : this.esc(char))).join("");
            return `<span class="hash-label">${this.esc(label)}</span><code>${chars}</code>`;
        }).join("")}</div>`;
    }

    clock(isoTime) {
        // The server's local time, "2026-11-23T14:02:31": show just the time of day.
        return String(isoTime).split("T").pop();
    }

    highlightParents(item, on) {
        const parents = item.dataset.parents.split(" ").filter(Boolean);
        this.byId("chain").querySelectorAll("li.node").forEach((other) => {
            other.classList.toggle("linked", on && parents.includes(other.dataset.hash));
        });
    }

    // ---------- Helpers ----------

    parseReply(reply) {
        if (reply.startsWith("Error")) {
            return {error: reply};
        }
        try {
            // The middleware records str() of the tool's dict reply: Python quotes, so swap them for JSON's.
            return JSON.parse(reply.replace(/'/g, '"'));
        } catch (error) {
            return {status: reply};
        }
    }

    clean(args) {
        return {
            employee_id: String(args.employee_id || "").trim().toUpperCase(),
            start_date: String(args.start_date || "").trim(),
            end_date: String(args.end_date || "").trim(),
        };
    }

    mark(value, expected, shown) {
        return value === expected ? this.esc(shown) : `<span class="wrong">${this.esc(shown)}</span>`;
    }

    dates(start, end) {
        const format = (iso) => {  // nested only to share the formatter between the two dates
            const date = new Date(`${iso}T00:00:00Z`);
            return isNaN(date) ? String(iso || "?")
                : date.toLocaleDateString("en-US", {month: "short", day: "numeric", year: "numeric", timeZone: "UTC"});
        };
        return start === end ? format(start) : `${format(start)} to ${format(end)}`;
    }

    time(iso) {
        return iso ? String(iso).slice(11, 19) : "";
    }

    short(hash) {
        return hash ? `${String(hash).slice(0, 10)}…` : "none";
    }

    setPill(id, tone, text) {
        const pill = this.byId(id);
        pill.className = `pill ${tone}`;
        pill.lastElementChild.textContent = text;
    }

    toast(text) {
        const toast = this.byId("toast");
        toast.textContent = text;
        toast.hidden = false;
        clearTimeout(this.toastTimer);
        this.toastTimer = setTimeout(() => { toast.hidden = true; }, 4500);
    }

    esc(value) {
        return String(value ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
    }

    byId(id) {
        return document.getElementById(id);
    }
}

window.addEventListener("DOMContentLoaded", () => new VerifierPage());
