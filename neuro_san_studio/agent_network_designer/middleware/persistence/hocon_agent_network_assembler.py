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

import json
from copy import copy as shallow_copy
from datetime import datetime
from datetime import timezone
from typing import Any

from neuro_san_studio.agent_network_designer.middleware.persistence.agent_network_assembler import (
    GENERATED_NETWORK_MAX_EXECUTION_SECONDS,
)
from neuro_san_studio.agent_network_designer.middleware.persistence.agent_network_assembler import (
    AgentNetworkAssembler,
)
from neuro_san_studio.agent_network_designer.middleware.persistence.agent_network_metadata_block import (
    AgentNetworkMetadataBlock,
)
from neuro_san_studio.agent_network_designer.middleware.persistence.designer_common_instructions import (
    DesignerCommonInstructions,
)

# The common instructions in the header and templates below come from DesignerCommonInstructions, which
# CommonInstructionStripper reads as well to strip copies of them from a definition.
HOCON_HEADER_START = (
    "{\n"
    "# Importing content from other HOCON files\n"
    "# The include keyword must be unquoted and followed by a quoted URL or file path.\n"
    "# File paths should be absolute or relative to the script's working directory, not the HOCON file location.\n"
    '# This "aaosa.hocon" file contains key-value pairs used for substitution.\n'
    "# Specifically, it provides values for the following keys:\n"
    "#   - aaosa_call\n"
    "#   - aaosa_instructions\n"
    "# IMPORTANT:\n"
    "# Ensure that you run `python -m neuro_san_studio run` from the top level of the repository.\n"
    "# The path to this substitution file is **relative to the top-level directory**,\n"
    "# so running the script from elsewhere may result in file not found errors.\n"
    '    include "registries/aaosa.hocon"\n'
    "\n"
    "# Optional metadata describing this agent network\n"
    '    "metadata": %s,\n'
    "\n"
    "# Load the shared LLM configuration from a single source of truth.\n"
    "# This allows users to change the model in one file rather than\n"
    "# modifying the configuration for each agent network.\n"
    "# Note that the file path here is relative to the root level of the repo.\n"
    '    include "config/llm_config.hocon",\n'
    "\n"
    f'    "max_execution_seconds": {GENERATED_NETWORK_MAX_EXECUTION_SECONDS},\n'
    "\n"
    # The instructions prefix text, which holds the network name, comes from _render_text (see _build_header).
    '   "instructions_prefix": '
)
HOCON_HEADER_REMAINDER = (
    ",\n"
    # The slot for the "demo_mode" entry, empty when demo mode is off (see _build_header).
    "%s"
    '   "tools": [\n'
)
# The front man's fixed lines come after the prefix, ahead of its own text, each indented by this much.
FRONT_MAN_LINES_INDENT: str = " " * 12
FRONT_MAN_LINES_TEXT: str = FRONT_MAN_LINES_INDENT + DesignerCommonInstructions.FRONT_MAN_LINES.replace(
    "\n", "\n" + FRONT_MAN_LINES_INDENT
)
# The closing quotes of a description are indented by this much in the file.
DESCRIPTION_CLOSING_INDENT: str = " " * 16
# The description and instructions slots take quoted text from _render_text, and the name and tools slots take
# quoted names from _render_string.
FRONT_MAN_TEMPLATE = (
    "        {\n"
    '            "name": %s,\n'
    '            "function": ${aaosa_call}{\n'
    # The slot after the description takes the optional sly_data_schema block (see
    # _render_sly_data_schema_block), which starts with the separating comma when present.
    '                "description": %s%s\n'
    "            },\n"
    '            "instructions": ${instructions_prefix} %s ${aaosa_instructions},\n'
    '            "tools": [%s]\n'
    "        },\n"
)
REGULAR_AGENT_TEMPLATE = (
    "        {\n"
    '            "name": %s,\n'
    '            "function": ${aaosa_call}{\n'
    '                "description": %s\n'
    "            },\n"
    '            "instructions": ${instructions_prefix} %s ${aaosa_instructions},\n'
    '            "tools": [%s]\n'
    "        },\n"
)
LEAF_NODE_AGENT_TEMPLATE = (
    "        {\n"
    '            "name": %s,\n'
    '            "function": ${aaosa_call}{\n'
    '                "description": %s\n'
    "            },\n"
    '            "instructions": ${instructions_prefix} %s %s,\n'
    "        },\n"
)
# fmt: off
# pylint: disable=implicit-str-concat
TOOLBOX_AGENT_TEMPLATE = "        {\n" '            "name": %s,\n' '            "toolbox": %s\n' "        },\n"
# fmt: on


class HoconAgentNetworkAssembler(AgentNetworkAssembler):
    """
    AgentNetworkAssembler implementation which creates a full hocon of a designed agent network
    from the agent network definition in sly data.

    Agent network definition is a structured representation of an agent network, expressed as a dictionary.
    Each key is an agent name, and its value is an object containing:
    - an instructions to the agent
    - a list of down-chain agents (agents reporting to it)
    """

    def __init__(self, demo_mode: bool):
        """
        Constructor

        :param demo_mode: Whether to include demo mode instructions for agents
        """
        self.demo_mode: bool = demo_mode

    # pylint: disable=too-many-arguments, too-many-positional-arguments
    async def assemble_agent_network(
        self,
        network_def: dict[str, Any],
        front_man_name: str,
        agent_network_name: str,
        sample_queries: list[str],
        client_token_mcp_headers: dict[str, list[str]] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """
        Substitutes value from agent network definition into the template of agent network HOCON file

        :param network_def: Agent network definition
        :param front_man_name: The name of the front man
        :param agent_network_name: The file name, without the .hocon extension
        :param sample_queries: List of sample queries for the agent network
        :param client_token_mcp_headers: Optional mapping of client-token MCP
                server URL to the header names the conversation supplied for it,
                driving the front man's sly_data_schema (see the base class)
        :param metadata: Metadata block to carry forward (see the base class);
                None builds the block from sample_queries alone

        :return: A full agent network HOCON as a string.
        """
        use_network_def: dict[str, Any] = shallow_copy(network_def)
        use_network_def = self._move_front_man_first(use_network_def, front_man_name)

        # Idempotent when the persistence middleware already built the block: the same queries
        # overlay the same block.
        block: dict[str, Any] = (
            AgentNetworkMetadataBlock(metadata, f"agent network {agent_network_name}")
            .merge_sample_queries(sample_queries)
            .as_dict()
        )
        # A rendered file always carries a creation date: this text is what a client downloads
        # and drops into a registries directory, so a block that has none is stamped here, as the
        # header always did. In file mode the persistence middleware has already stamped both
        # dates and this is a no-op. In reservations mode the block deliberately has no studio
        # dates (a reservation is a new network on every save; neuro-san records its write time
        # as stored_at), so only the downloadable text gets the date, not the deployed spec.
        block.setdefault(AgentNetworkMetadataBlock.DATE_CREATED_KEY, datetime.now(tz=timezone.utc).isoformat())
        header: str = self._build_header(agent_network_name, block)

        sly_data_schema_block: str = self._render_sly_data_schema_block(
            self.build_mcp_sly_data_schema(use_network_def, client_token_mcp_headers)
        )

        body: list[str] = []
        for agent_name, agent in use_network_def.items():
            body.append(self._render_agent_block(agent_name, agent, front_man_name, sly_data_schema_block))

        return header + "".join(body) + "]\n}\n"

    def _move_front_man_first(self, network_def: dict[str, Any], front_man_name: str) -> dict[str, Any]:
        """
        Ensure the front man is the first item in the ordered dict.

        :param network_def: Agent network definition
        :param front_man_name: The name of the front man

        :return: Updated network definition with the front man first.
        """
        if front_man_name != next(iter(network_def)):
            front_man: dict[str, Any] = network_def.pop(front_man_name)
            return {front_man_name: front_man, **network_def}
        return network_def

    def _build_header(self, agent_network_name: str, metadata: dict[str, Any]) -> str:
        """
        Build the header of the HOCON agent network file.

        :param agent_network_name: The file name, without the .hocon extension
        :param metadata: The merged metadata block to write, as returned by
                AgentNetworkMetadataBlock.as_dict(); may be empty

        :return: The header of the HOCON agent network file as a string.
        """
        # The block is rendered as JSON rather than the former hand-built triple-quoted list so
        # that arbitrary keys carry forward (issue #1398) and so that a query containing three
        # double quotes or a tab, which broke the triple-quoted rendering, survives a round trip
        # (see _render_json_block for what pyhocon still cannot read back).
        metadata_block: str = self._render_json_block(metadata, " " * 4)
        demo_mode_block: str = (
            f'   "demo_mode": "{DesignerCommonInstructions.DEMO_SENTENCE}",\n' if self.demo_mode else ""
        )
        # The network name is client input, so the prefix goes through _render_text like an agent's text: a name
        # with three double quotes would otherwise close the triple-quoted block and the rest would be read as HOCON.
        prefix_text: str = (
            DesignerCommonInstructions.PREFIX_OPENING
            + " "
            + agent_network_name
            + ".\n"
            + DesignerCommonInstructions.PREFIX_RULES
        )

        return (
            HOCON_HEADER_START % metadata_block
            + self._render_text(prefix_text)
            + HOCON_HEADER_REMAINDER % demo_mode_block
        )

    @staticmethod
    def _render_json_block(value: dict[str, Any], indent: str) -> str:
        """
        Render a dict as an indented HOCON object fragment.

        JSON is valid HOCON, and json.dumps keeps every key and value double-quoted, so the
        fragment always parses as written: HOCON performs no ${...} substitution inside
        double-quoted strings, newlines, tabs and quotes inside values come out as JSON
        escapes that pyhocon reads back verbatim, and ensure_ascii=False keeps non-ASCII text
        (and non-ASCII keys, which pyhocon would not un-escape) as raw characters. pyhocon has
        three reading limits: keys come back raw (a double quote, a backslash or a control
        character in a key does not survive), control characters other than tab, newline and
        carriage return come back as their escape text, and empty strings are dropped from
        lists. AgentNetworkMetadataBlock drops exactly those entries from the metadata block
        before it gets here (see HoconStorabilityUtil), so it reads back as written; the
        schema block holds URLs, header names and fixed text, which never contain them. The
        text is split on the newline character only: str.splitlines() would also split on the
        Unicode line and paragraph separators and on NEL inside a value and corrupt the file.

        :param value: The dict to render
        :param indent: The indentation of the key the fragment follows; every line but the
                first ("{", which lands right after the key) is prefixed with it
        :return: The rendered fragment, starting with "{" and ending with "}"
        """
        lines: list[str] = json.dumps(value, indent=4, ensure_ascii=False).split("\n")
        body_lines: list[str] = [lines[0]]
        for line in lines[1:]:
            body_lines.append(indent + line)
        return "\n".join(body_lines)

    @staticmethod
    def _render_sly_data_schema_block(schema: dict[str, Any] | None) -> str:
        """
        Render the front man's sly_data_schema as a HOCON fragment for the
        FRONT_MAN_TEMPLATE slot that follows the description.

        :param schema: The schema dict from build_mcp_sly_data_schema, or None

        :return: "" when there is no schema (leaving the template output
                unchanged), else a block starting with the comma that
                separates it from the description entry. JSON is valid
                HOCON, and the fragment always parses as written because
                json.dumps keeps every key and value double-quoted and
                HOCON performs no ${...} substitution inside double-quoted
                strings (json.dumps does NOT escape $ or { — a URL
                containing ${...} survives verbatim, safely, only thanks to
                the quoting). ensure_ascii=False keeps a non-ASCII URL key
                as its raw character: pyhocon does not decode \\uXXXX
                escapes, so an escaped key would read back as literal text
                that no longer matches the raw URL in the tools list.
        """
        if not schema:
            return ""
        indent: str = " " * 16
        body: str = HoconAgentNetworkAssembler._render_json_block(schema, indent)
        return f',\n{indent}"sly_data_schema": {body}'

    def _render_agent_block(
        self, agent_name: str, agent: dict[str, Any], front_man_name: str, sly_data_schema_block: str = ""
    ) -> str:
        """
        Render a single agent block depending on its type.

        :param agent_name: The name of the agent
        :param agent: The agent definition
        :param front_man_name: The name of the front man
        :param sly_data_schema_block: Rendered sly_data_schema fragment for the
                front man's function block ("" for none)

        :return: The rendered agent block as a string.
        """
        # Note that `get() or`` pattern is used to avoid issues if the field is set to None.
        raw_tools: list[str] = agent.get("tools") or []
        tools: str = self._format_tools(raw_tools)
        description: str = (agent.get("description") or "").strip()
        instructions: str = (agent.get("instructions") or "").strip()
        name_text: str = self._render_string(agent_name)

        if agent_name == front_man_name:
            use_description = description or "An assistant that answers inquiries from the user."
            return FRONT_MAN_TEMPLATE % (
                name_text,
                self._render_text(use_description, DESCRIPTION_CLOSING_INDENT),
                sly_data_schema_block,
                self._render_text(FRONT_MAN_LINES_TEXT + "\n" + instructions),
                tools,
            )

        description_text: str = self._render_text(description, DESCRIPTION_CLOSING_INDENT)
        if raw_tools:
            return REGULAR_AGENT_TEMPLATE % (name_text, description_text, self._render_text(instructions), tools)

        if instructions:
            demo_prefix = "${demo_mode}" if self.demo_mode else ""
            return LEAF_NODE_AGENT_TEMPLATE % (
                name_text,
                description_text,
                demo_prefix,
                self._render_text(instructions),
            )
        return TOOLBOX_AGENT_TEMPLATE % (name_text, name_text)

    @staticmethod
    def _render_text(text: str, closing_indent: str = "") -> str:
        """
        Quote multi-line text so that the file can hold any text: an agent's description or instructions, or the
        instructions prefix that holds the network name.

        The text goes on lines of its own between triple quotes, so a multi-line text stays readable. pyhocon reads
        a tab there back as spaces. Triple quotes cannot hold three double quotes, so a text with them is written
        as one double-quoted string from _render_string instead, which reads back as written.

        :param text: The text to quote
        :param closing_indent: The spaces before the closing quotes, part of the value in both forms
        :return: The quoted text
        """
        value: str = "\n" + text + "\n" + closing_indent
        if '"""' not in text:
            return '"""' + value + '"""'
        return HoconAgentNetworkAssembler._render_string(value)

    @staticmethod
    def _render_string(value: str) -> str:
        """
        Quote a value as one double-quoted HOCON string, so that it stays a string whatever it holds.

        The value may be client input, such as an agent name or a tool reference. Written between double quotes as
        it is, a double quote in it would close the string, and the rest would be read as HOCON: a ${...} there
        would pull in an environment variable and an include would read another file. So the string escapes the
        backslash, the double quote, the line break, the carriage return and the tab, the backslash first. Those are
        escapes pyhocon reads back, and HOCON does no ${...} substitution inside a double-quoted string, so the value
        reads back as written. Every other character is kept as it is, so a plain name is written unchanged.

        :param value: The value to quote
        :return: The quoted value
        """
        escaped: str = value.replace("\\", "\\\\").replace('"', '\\"')
        escaped = escaped.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
        return '"' + escaped + '"'

    def _format_tools(self, tools: list[str]) -> str:
        """
        Format a list of tool references into the inside of a HOCON array, each one quoted by _render_string.

        :param tools: List of tool references: agent names, toolbox names, network references or URLs

        :return: Formatted tools as a string.
        """
        rendered: list[str] = []
        for tool in tools:
            # An entry that is not a string, such as an MCP server dict, is written as its str() text.
            rendered.append(self._render_string(str(tool)))
        return ", ".join(rendered)
