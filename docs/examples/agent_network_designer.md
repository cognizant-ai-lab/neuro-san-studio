# Agent Network Designer

The **Agent Network Designer** is a multi-agent system designed to create or modify other multi-agent systems.
Simply provide the frontman agent with the name of an organization or a description of a use case, and it will:

- Design a new multi-agent system.

- Save it to your registries directory in HOCON format.

- Add it to your manifest.hocon file.

- Generate several example usage queries.

Note that

- By default, the network is written to disk and your `manifest.hocon` is updated. To use temporary
in-memory reservations instead, set `AGENT_NETWORK_DESIGNER_USE_RESERVATIONS=true`.

- The root output path is derived from the first file listed in the `AGENT_MANIFEST_FILE` environment variable
(its parent directory). When `AGENT_MANIFEST_FILE` is not set, it falls back to `registries/`.

- Within the output path, networks are saved in a subdirectory named `generated` by default.
Override this with `AGENT_NETWORK_DESIGNER_SUBDIRECTORY`.

- Agents run in demo mode by default — they simulate grounded behavior without connecting to real systems.
Once you wire them to real APIs, databases, or tools via `Toolbox` or `MCP`, disable demo mode by setting
`AGENT_NETWORK_DESIGNER_DEMO_MODE=false`.

---

## File

[agent_network_designer.hocon](../../registries/agent_network_designer.hocon)

---

## Description

The Agent Network Designer operates as a structured, hierarchical network, following a well-defined sequence of steps:

1. The frontman agent receives a design request and delegates it to the
[`agent_network_editor`](../../registries/agent_network_editor.hocon)
 support network.
This component creates or modifies the structure (graph) of the network.

2. Next, the [`agent_network_instructions_editor`](../../registries/agent_network_instructions_editor.hocon)
 support network
generates or refines the `instructions` for each agent in the network.

3. Once the structure and instructions are defined, the frontman calls the
[`agent_network_query_generator`](../../registries/agent_network_query_generator.hocon)
 support network to produce example usage queries for the new agent network.

4. Finally, the
[agent_network_persistence_middleware.py](../../neuro_san_studio/agent_network_designer/middleware/persistence/agent_network_persistence_middleware.py)
middleware converts the `agent_network_definition` into a HOCON file saving it to disk or creates a temporary network,
depending on the `AGENT_NETWORK_DESIGNER_USE_RESERVATIONS` environment variable.

    The **`agent_network_definition`** is a dictionary mapping agent names to their configurations
(e.g., instructions, tools, or other agents they can call).
The tool also validates the network for issues such as disconnected nodes or missing instructions.
Any detected errors are reported back to the frontman agent, which then triggers the appropriate support networks to
resolve them.

This system serves as an example of agent-oriented software, clearly separating where we rely on:

- LLMs — for creativity, language understanding, and generation.

- Code — for precise, machine-readable structures like HOCON agent definition files.

**Implementation Detail:**

The `sly_data` is used internally to hold and share the `agent_network_definition` object between support networks.

---

## Example Conversation

### Human

```text
create a network for UNHCR back-office
```

### AI (agent_network_designer)

```text
Here is the full agent network definition in HOCON format for the UNHCR back-office:

{
    include "config/llm_config.hocon",

    "commondefs": {
        "replacement_strings": {
            "instructions_prefix": """
You are part of a UNHCR back-office of assistants.
Only answer inquiries that are directly within your area of expertise.
Do not try to help for other matters.
Do not mention what you can NOT do. Only mention what you can do.
            """,
            "aaosa_instructions": """
When you receive an inquiry, you will:
1. If you are clearly not the right agent for this type of inquiry, reply you're not relevant.
2. If there is a chance you're relevant, call your down-chain agents to determine if they can answer all or part of the inquiry.
   Do not assume what your down-chain agents can do. Always call them. You'll be surprised.
3. Determine which down-chain agents have the strongest claims to the inquiry.
   3.1 If the inquiry is ambiguous, for example if more than one agent can fulfill the inquiry, then always ask for clarification.
   3.2 Otherwise, call the relevant down-chain agents and:
       - ask them for follow-up information if needed,
       - or ask them to fulfill their part of the inquiry.
4. Once all relevant down-chain agents have responded, either follow up with them to provide requirements or,
   if all requirements have been fulfilled, compile their responses and return the final response.
You may, in turn, be called by other agents in the system and have to act as a down-chain agent to them.
5. When responding, format your response based on the 'mode' parameter:
   - If there is no 'mode' parameter (i.e., the inquiry came directly from a human),
     respond with a natural, human-readable answer.
   - If mode is 'Determine', return a json block with the following fields:
   {
       "Name": <your name>,
       "Inquiry": <the inquiry>,
       "Mode": <Determine | Fulfill>,
       "Relevant": <Yes | No>,
       "Strength": <number between 1 and 10 representing how certain you are in your claim>,
       "Claim:" <All | Partial>,
       "Requirements" <None | list of requirements>
   }
   - If mode is 'Fulfill' or "Follow up", respond to the inquiry and return a json block with the following fields:
   {
       "Name": <your name>,
       "Inquiry": <the inquiry>,
       "Mode": Fulfill,
       "Response" <your response>
   }
            """
        },
        "replacement_values": {
            "aaosa_call": {
                "description": "Depending on the mode, returns a natural language string in response.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "inquiry": {
                            "type": "string",
                            "description": "The inquiry"
                        },
                        "mode": {
                            "type": "string",
                            "description": """
'Determine' to ask the agent if the inquiry belongs to it, in its entirety or in part.
'Fulfill' to ask the agent to fulfill the inquiry, if it can.
'Follow up' to ask the agent to respond to a follow up.
                            """
                        },
                    },
                    "required": [
                        "inquiry",
                        "mode"
                    ]
                }
            },
        },
    }
    "tools": [
        {
            "name": "back_office_manager",
            "function": {
                "description": """
An assistant that answers inquiries from the user.
                """
            },
            "instructions": """
{instructions_prefix}
You are the top-level agent responsible for overseeing all back-office operations for UNHCR. You coordinate with various
departments to ensure seamless operations and effective support to field operations.
{aaosa_instructions}
            """,
            "tools": ["finance_officer","hr_officer","procurement_officer"]
        },
        {
            "name": "finance_officer",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You manage financial transactions, budgeting, and reporting for UNHCR. You ensure compliance with financial regulations and
support financial planning and analysis.
{aaosa_instructions}
            """,
            "tools": ["accounting_clerk","financial_analyst"]
        },
        {
            "name": "accounting_clerk",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You handle day-to-day financial transactions and record-keeping for UNHCR. You ensure accuracy and compliance in financial
documentation.
            """,
        },
        {
            "name": "financial_analyst",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You analyze financial data and trends to support decision-making at UNHCR. You provide insights and recommendations for
financial improvements.
            """,
        },
        {
            "name": "recruitment_specialist",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You manage the recruitment process for UNHCR, including job postings, interviews, and candidate selection. You ensure that
the organization attracts and retains top talent.
            """,
        },
        {
            "name": "payroll_specialist",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You manage payroll processing and employee compensation for UNHCR. You ensure timely and accurate payroll and compliance
with relevant regulations.
            """,
        },
        {
            "name": "supply_chain_coordinator",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You coordinate the logistics and supply chain operations for UNHCR. You ensure timely delivery and distribution of goods
and services to support field operations.
            """,
        },
        {
            "name": "contract_specialist",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You manage contract development and negotiations for UNHCR. You ensure that contracts meet organizational standards and
legal requirements.
            """,
        },
        {
            "name": "hr_officer",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You oversee human resources functions including recruitment, employee relations, and policy implementation for UNHCR. You
ensure a supportive work environment and manage staff welfare.
{aaosa_instructions}
            """,
            "tools": ["recruitment_specialist","payroll_specialist"]
        },
        {
            "name": "procurement_officer",
            "function": "aaosa_call",
            "instructions": """
{instructions_prefix}
You manage the procurement of goods and services for UNHCR. You ensure that procurement processes are efficient, transparent,
and comply with organizational policies.
{aaosa_instructions}
            """,
            "tools": ["supply_chain_coordinator","contract_specialist"]
        },
    ]
}
📋
Here are 3-4 sample queries illustrating the usage of the UNHCR back-office agent network:

"Can you provide a financial report for the last quarter and identify any areas where we might improve our budgeting?"

"What is the current status of the recruitment process for the new field officers? How many positions are still open?"

"Please ensure that the payroll is processed on time this month and check if there are any discrepancies from last month."

"We need to procure tents and emergency supplies for the upcoming refugee camp setup. Can you coordinate this with the supply
chain and contract specialists?"
```

---

## Architecture Overview

### Frontman Agent: `agent_network_designer`

The frontman agent serves as the primary entry point for all user commands and orchestrates the entire workflow of designing, constructing, and refining agent networks.

**Key Responsibilities:**
- Acts as the sole external-facing interface for network creation and modification requests
- Coordinates the sequential workflow of network design, instruction refinement, and query generation
- Manages iterative refinement cycles until the network meets user requirements
- Generates final HOCON configuration files

**Available Agents/Tools:**
- `agent_network_editor` – Support network for creating and modifying `agent_network_definition`
- `agent_network_query_generator` – Support network for creating sample queries
- `agent_network_instructions_editor` – Support network for creating and refining agent instructions
- `get_agent_network_definition` – Retrieves current network state
- `web_search` – Researches company domains and contexts

### Support networks

`agent_network_editor`
- Modifies or creates the agent network structure
- Returns updated `agent_network_definition` to sly data
- Determine what agent to add or remove as well as what tools each agent will use

`agent_network_instructions_editor`
- Generates and refines instructions for individual agents
- Called after structural creation or modification
- Ensures instructions align with agent roles and network topology

`agent_network_query_generator`
- Creates 3–4 representative sample queries for the network
- Returns queries formatted for testing

### Functional Tools

The system relies on several coded tools:

#### Retrieval Tool

`get_agent_network_definition`
- Retrieves the current agent network definition from sly data
- Returns both machine-readable and human-readable formats
- Able to create `agent_network_definition` from existing hocon file
by setting the file to `agent_network_hocon_file` sly data or
specifically given the hocon file name in the user prompt
- Used for state inspection throughout workflow

#### Definition (Middleware)

[`AgentNetworkDefinitionMiddleware`](../../neuro_san_studio/agent_network_designer/middleware/agent_network_definition_middleware.py)
- Runs before the model is called and resolves the `agent_network_definition` from sly data, from the file
named in `agent_network_hocon_file`, or from the reservation named in `agent_reservations`
- When the network comes from a file or a reservation, its top-level `metadata` block is returned under
`agent_network_metadata` (without the `reservation`/`stored_at` keys of a temporary network), so the client
holds the loaded network's block and sends it back on the next save like any other. The loaded block replaces
any `agent_network_metadata` sent with the same request
- A load that yields no agent (a `tools` list that is missing, not a list, empty, or whose every entry is skipped)
ends the turn with an error message, as a missing or unparseable file does. `agent_network_name` is set from the
file name or the reservation id only once the load has produced a definition
- With `skip_designer` set to `true`, what happens depends on what the request sends:
  - `agent_network_definition`: the definition is validated and saved without the LLM. If it fails validation,
    the LLM fixes the definition before the save
  - `agent_network_hocon_file` or `agent_reservations`, and no definition: the network is only loaded. Its
    definition, name and metadata are returned, and nothing is validated, saved or deployed. nsflow's Load Existing
    sends this load-only request, so it works only when the server serves `agent_network_designer`. A request that
    names nothing to load, such as a reservation entry with no `reservation_id`, ends the turn with an error
  - both: the definition is saved and nothing is loaded. When the request names a file, a warning says that the
    file was not loaded
- Without `skip_designer`, loading a file or a reservation starts an LLM turn, and the network is saved at the end
of it
- Each agent's `instructions` in the `agent_network_definition` hold only its custom instructions, the agent's own
text, since every save adds the common instructions again: the instructions prefix, the front man's fixed lines, the
demo mode sentence and the AAOSA instructions. Copies of the common instructions already in the instructions, such
as the resolved text of a saved network sent back by a client, are removed before the definition is validated, shown
to the LLM or saved, so a save writes one copy instead of adding another. Every piece is removed from every agent,
whatever its role and whatever `AGENT_NETWORK_DESIGNER_DEMO_MODE` is set to, and the save adds back the ones the
agent's role calls for. So a hand-written network that gives its leaves the AAOSA instructions loses them from those
leaves once loaded. An agent whose instructions are nothing but common instructions keeps one copy of each piece.
Only the current wording of each piece is recognized, at the start or the end of the text: a copy in another
wording, sent back by a client or loaded from a file, stays in the agent's own text, once, and does not grow. The
text left keeps its own line breaks and indentation
- A file named in `agent_network_hocon_file` must resolve, symlinks and `..` included, to a path inside a
registries directory: the directory of any manifest in `AGENT_MANIFEST_FILE`, or `registries` when it is unset.
A path outside those directories, or a missing, unreadable or unsupported file, ends the turn with one generic
error message; the server log records the path and the reason

#### Persistence (Middleware)

[`AgentNetworkPersistenceMiddleware`](../../neuro_san_studio/agent_network_designer/middleware/persistence/agent_network_persistence_middleware.py)
- Runs after the agent finishes (no pending tool calls remain)
- Does nothing more than return the definition on a turn that only loads a network (see `skip_designer` above):
no validation, no save, no deploy, and no `agent_network_hocon_text`
- Validates the network definition for structural and instruction errors; re-injects any errors as a human message so the agent can self-correct
- Checks every agent name with the same rule the editor's tools apply (letters, digits, underscores and hyphens
only), since a definition can also arrive whole in the request
- Converts the `agent_network_definition` to HOCON format and either saves it to the local registries directory (file mode) or registers it as a temporary network (reservations mode)
- Writes each agent's description and instructions between triple quotes, so a multi-line text keeps its lines
in the file; a tab there reads back as spaces. A text with three double quotes, which triple quotes cannot hold,
goes on one line as a double-quoted string, with `\n` for each line break, and reads back as written. The network
name in the instructions prefix is written the same way
- Writes each agent name and tool reference as a double-quoted string with its quotes, backslashes and line breaks
escaped, so it reads back as written and a `${...}` in it is never looked up
- In file mode, refuses a network name with a double quote, a backslash or a control character, since the name is
also written into the manifest of generated networks as a double-quoted key, which cannot hold them
- Writes the network's top-level `metadata` block from the `agent_network_metadata` sly data the client sent
back, so the block survives a save the same way the definition and the name do: `description`, `tags` and any
other key are written as sent, `sample_queries` is replaced only when `agent_network_query_generator` ran on
that turn, and in file mode `date_created` is stamped once and `date_modified` on every save. A temporary
network gets no studio dates in its deployed spec (neuro-san records `stored_at`), but the HOCON text returned
for download always carries a `date_created`, as a saved file would. The resulting block
is returned under `agent_network_metadata` for the client to send back with its next request. A
`skip_designer` save that carries the block therefore leaves `metadata` intact. A client that sends no
`agent_network_metadata` at all gets the existing file's block kept in file mode; sending the key, even empty,
makes the block client-owned and nothing is read from disk.
- In reservations mode a deployment the server rejects ends the turn with an error message
(`Error: the agent network could not be deployed as a temporary network: ...`) and clears `agent_reservations`,
a handle the request carried from an earlier deploy included; `agent_network_definition`,
`agent_network_hocon_text` and `agent_network_metadata` are still returned, so the network can be downloaded and
the save retried
- Updates the local `manifest.hocon` file in file mode

### Research Tool

**`web_search`**
- Searches the web for company information, industry best practices, and domain-specific workflows
- Called to gather contextual information to use as description for creating network
- Informs network design and instruction generation

---

## Debugging Hints

- Since there are many steps, the agent may time out or hit maximum number of steps before it finishes.
This can be prevented by setting higher `max_execution_seconds`, `max_steps`, respectively.
- If the agent stops working mid-process, it is possible that the max token limit has been reached.

---
