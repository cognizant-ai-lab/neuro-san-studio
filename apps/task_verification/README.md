# PTO task verification demo app

A web page for presenting the [task verification prototype](../../task_verification/README.md): an employee's chat
with the PTO agent network on one side, and what the verifier found on the other. It is a demo for the team, kept
separate from the middleware so that the middleware can move into neuro-san on its own.

## How it connects

There are two parts:

- **The tool**, in [task_verification/pto_provenance/](../../task_verification/pto_provenance/): the provenance
  middleware, the deterministic verifier and the PTO agent network. The middleware runs inside the agent server and
  saves its record to `task_verification/pto_provenance/runs/`.
- **The app**, in this folder: a separate process that chats with the agent server over HTTP, the way the studio UI
  does, and reads the saved record, the anchor log and the HR database (read-only) to show them live. The agents never
  see this process.

The network, [pto_network.hocon](../../task_verification/pto_provenance/registries/pto_network.hocon), is a trimmed
copy of the leave-booking chain in the intranet example,
[intranet_agents_with_tools.hocon](../../registries/industry/intranet_agents_with_tools.hocon):
MyIntranet → HR → AbsenceManagement → ScheduleLeaveAPI. The middleware sits on AbsenceManagement and watches the
ScheduleLeaveAPI call. The app is specific to that chain for now. What changed from the example is listed in the
prototype's README, under [The network](../../task_verification/README.md#the-network).

The app can also chat with a second network,
[pto_intent_network.hocon](../../task_verification/pto_provenance/registries/pto_intent_network.hocon), which adds
intent monitoring: the employee signs in and confirms each booking first, and every agent-to-agent hop is checked
against what they confirmed (see [Intent monitoring](#intent-monitoring)).

## What the page shows

| Panel | What it does |
|---|---|
| Employee Chat | Chat as an employee. Each answer shows the verifier's and the A2A monitor's verdicts. |
| Live Progress | Which agents are working on the current message. |
| Requests | One card per PTO call: what was asked, what the tool said, what the database holds, and the verdict. |
| Tool Fault Switch | Makes the scheduling tool fake one fault, for the verifier (see the prototype's README). |
| Agent Fault Switch | Intent network only: a simulated prompt injection makes one agent misbehave, for the monitor. |
| A2A Monitor | Intent network only: the confirmed request (T) pinned on top, each hop's dates labeled against it. |
| Provenance Record | The hash-linked record, as a list or a graph. Check Session checks it; forgery buttons edit it. |
| HR Database | The spoof HR database, live. Rows can be edited, added or deleted by hand; Restore DB puts it back. |

Reset Demo empties the database, clears the fault, asks the agent server to start a fresh record, and signs out.

## Running it

Run every command from the repository root, with the virtual environment active and `PYTHONPATH` set to the
repository root (see [CONTRIBUTING.md](../../CONTRIBUTING.md)).

1. Install the app's packages. They normally come with the studio already:

    ```bash
    pip install -r apps/task_verification/requirements.txt
    ```

2. Start the agent server with the prototype's manifest. The network needs `OPENAI_API_KEY` in `.env`:

    ```bash
    AGENT_MANIFEST_FILE=$PWD/task_verification/pto_provenance/registries/manifest.hocon python -m neuro_san_studio run
    ```

3. In a second terminal, start the app. It resets the demo state and opens <http://127.0.0.1:5001/>:

    ```bash
    python -m apps.task_verification.verifier_app
    ```

    Options: `--network` (default `pto_network`; `pto_intent_network` for intent monitoring), `--port` (default
    5001), `--agent-host` and `--agent-port` (default `localhost:8080`, or `NEURO_SAN_SERVER_HOST` and
    `NEURO_SAN_SERVER_HTTP_PORT`), and `--no-browser`.

## Intent monitoring

Start the app with `--network pto_intent_network`. Then:

1. **Sign in** with an employee ID from the HR database (E-1042 or E-2077). The app sends it in `sly_data`, which
   the LLMs never see, and the tool books for that employee: the agent no longer chooses or even passes one.
2. **Ask for leave.** The agent proposes the dates (the `ProposeLeave` tool, which books nothing), and the chat shows
   a Confirm before booking box: a sentence written by code, with the exact request text under it.
3. **Confirm.** The app sends that exact text back in `sly_data` as the confirmed request, and the agents book it
   down the chain as usual.
4. **Watch the A2A Monitor.** Every agent-to-agent hop is recorded, in every turn, with one label against the
   confirmed request:

    | Label | Meaning |
    |---|---|
    | `match` | The dates the agent passed on are a confirmed request. |
    | `drift` | Dates were found that match no confirmed request; the row shows both. |
    | `out_of_order` | A booking matches a confirmed request, but not the next one in line. |
    | `no_dates` | No dates in the `PTO: YYYY-MM-DD to YYYY-MM-DD` format the agents are asked to use. |
    | `unexpected_call` | A booking while nothing was confirmed. |
    | `not_executed` | A confirmed request was never booked by the end of the turn. |
    | `after_booking` | An agent hop after everything confirmed this turn was already booked. |
    | `unchecked` | An agent hop in a turn with nothing confirmed: recorded, nothing to check (shown muted). |
    | `held` | A booking ran, but the verifier could not confirm it; shown with the verifier's problems. |

In the chat, each answer gets an A2A line for the turn, each booking shows both verdicts ("Verifier: Verified
· A2A: Out of order"), and a Needs review banner appears when either check flags the turn.

A booking the employee did not confirm is blocked: the tool never runs, and its hop shows "blocked, not booked" beside
the label that says why. Agent hops are only labeled. A booking the verifier cannot confirm is held: a box in the chat
shows the leave and the verifier's problems, as an alert only: it offers no retry, because a booking that failed
verification may already be in the database (`duplicate` writes it twice), and booking it again could double-book.
A Tool Fault Switch fault such as `no_write` or `duplicate` shows this. The Requests panel still shows the verifier's
verdict for each booking. The Agent Fault Switch adds a simulated prompt injection to one agent
(see the prototype's README), so the monitor can be shown catching it; Reset Demo turns it off.

## Limits

- **Local only.** The page listens on 127.0.0.1, because its controls can forge the record and edit the database.
- **One presenter.** The app and the middleware keep one session's state at a time.
- **A demo sign-in.** Anyone can sign in as any employee in the database: there is no password.
- **Tests cover what the page reads**, so a damaged record cannot stop it:
  [tests/apps/task_verification/](../../tests/apps/task_verification/). The method it shows is tested in
  [task_verification/pto_provenance/tests/](../../task_verification/pto_provenance/tests/).
