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
ScheduleLeaveAPI call. The app is specific to that chain for now.

## What the page shows

| Panel | What it does |
|---|---|
| Employee Chat | Chat with `pto_network` as an employee. New Chat starts a fresh conversation. |
| Live Progress | Which agents are working on the current message. |
| Requests | One card per PTO call: what was asked, what the tool said, what the database holds, and the verdict. |
| Fault Switch | Makes the scheduling tool fake one fault (see the prototype's README). |
| Provenance Record | The hash-linked record, as a list or a graph. Check Session checks it; forgery buttons edit it. |
| HR Database | The spoof HR database, live. Rows can be edited, added or deleted by hand; Restore DB puts it back. |

Reset Demo empties the database, clears the fault, and asks the agent server to start a fresh record.

## Running it

Run every command from the repository root, with the virtual environment active and `PYTHONPATH` set to the
repository root (see [CONTRIBUTING.md](../../CONTRIBUTING.md)).

1. Install the app's packages. They normally come with the studio already:

    ```bash
    pip install -r apps/task_verification/requirements.txt
    ```

2. Start the agent server with the prototype's manifest. The network needs `ANTHROPIC_API_KEY` in `.env`:

    ```bash
    AGENT_MANIFEST_FILE=$PWD/task_verification/pto_provenance/registries/manifest.hocon python -m neuro_san_studio run
    ```

3. In a second terminal, start the app. It resets the demo state and opens <http://127.0.0.1:5001/>:

    ```bash
    python -m apps.task_verification.verifier_app
    ```

    Options: `--port` (default 5001), `--agent-host` and `--agent-port` (default `localhost:8080`, or
    `NEURO_SAN_SERVER_HOST` and `NEURO_SAN_SERVER_HTTP_PORT`), and `--no-browser`.

## Limits

- **Local only.** The page listens on 127.0.0.1, because its controls can forge the record and edit the database.
- **One presenter.** The app and the middleware keep one session's state at a time.
- **Tests cover what the page reads**, so a damaged record cannot stop it:
  [tests/apps/task_verification/](../../tests/apps/task_verification/). The method it shows is tested in
  [task_verification/pto_provenance/tests/](../../task_verification/pto_provenance/tests/).
