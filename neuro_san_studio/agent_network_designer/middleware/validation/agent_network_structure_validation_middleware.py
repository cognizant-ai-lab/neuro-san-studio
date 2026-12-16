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

from typing import Any

from neuro_san.internals.validation.network.structure_network_validator import StructureNetworkValidator
from neuro_san.internals.validation.network.toolbox_network_validator import ToolboxNetworkValidator
from neuro_san.internals.validation.network.url_network_validator import UrlNetworkValidator

from neuro_san_studio.agent_network_designer.common.agent_name_guard import AgentNameGuard
from neuro_san_studio.agent_network_designer.middleware.validation.agent_network_validation_middleware import (
    AgentNetworkValidationMiddleware,
)
from neuro_san_studio.agent_network_designer.tools.get_external_network import GetExternalNetwork
from neuro_san_studio.agent_network_designer.tools.get_mcp_tool import GetMcpTool
from neuro_san_studio.agent_network_designer.tools.get_toolbox import GetToolbox


class AgentNetworkStructureValidationMiddleware(AgentNetworkValidationMiddleware):
    """
    Middleware that validates an agent network definition after each agent turn.

    Runs structural, toolbox, and URL validators against the current network
    definition stored in sly_data. If validation errors are found, a human
    message containing the errors is injected and control jumps back to the
    model so it can self-correct.
    """

    def no_network_error_message(self) -> str:
        """Return the error message when no agent network definition is found."""

        return "Error: No agent network found. Please create a new agent network using `create_new_network` tool"

    def validation_label(self) -> str:
        """Return a label for log messages (e.g. 'Structure', 'Instructions')."""
        return "Structure"

    async def validate(self, network_def: dict[str, Any]) -> list[str]:
        """
        Run validators against the network definition.

        :param network_def: The agent network definition to validate
        :return: A list of error strings (empty if valid)
        """

        # Get infos from the agent network editor's tools. All three
        # come from their process-wide caches. Validating against the
        # shared external network cache cannot contradict the list the LLM
        # was shown, because the manifest does not change mid-conversation:
        # server deployments never write it at runtime — generated networks
        # are only saved into the local manifest on local runs, where the
        # fingerprint TTL bounds any staleness from the designer's own saves.
        external_network_names: list[str] = await GetExternalNetwork.get_external_network_names()
        # The designer's servers plus the per-conversation servers the
        # client supplied auth headers for via sly_data (nsflow injects one
        # per connected server when chatting with the designer). The URL
        # validator accepts any http(s) URL anyway; this list fills the
        # "Available URLs" hint in its errors. get_designer_mcp_servers
        # returns a fresh copy, so appending here cannot corrupt the shared cache.
        mcp_servers: list[str] = await GetMcpTool.get_designer_mcp_servers()
        for url in GetMcpTool.sly_data_http_header_urls(self.sly_data):
            if url not in mcp_servers:
                mcp_servers.append(url)
        toolbox_tools: dict[str, Any] = await GetToolbox.get_toolbox_info()

        return (
            # The structure validator checks for the following structural issues:
            # - tools shape: the tools field must be a list of strings or dictionaries
            # - cyclic networks: the network must not contain cycles
            # - missing agents: all agents referred to in "tools" must be defined in the network
            # - unreachable nodes: all agents must be reachable
            StructureNetworkValidator().validate(network_def)
            + ToolboxNetworkValidator(toolbox_tools).validate(network_def)
            + UrlNetworkValidator(external_network_names, mcp_servers).validate(network_def)
            + self._agent_name_errors(network_def)
        )

    @staticmethod
    def _agent_name_errors(network_def: dict[str, Any]) -> list[str]:
        """
        Check every agent name in the definition with AgentNameGuard, the rule the editor's tools apply when they
        create or rename an agent.

        A definition can also arrive whole in the request, without going through those tools, so the names are
        checked here as well. A valid name holds only letters, digits, underscores and hyphens, so it can never
        break out of the quotes it is written between in a saved network file.

        :param network_def: The agent network definition to check
        :return: One error string for each invalid agent name, empty if all are valid
        """
        errors: list[str] = []
        for agent_name in network_def.keys():
            error: str | None = AgentNameGuard.agent_name_error(agent_name)
            if error is not None:
                errors.append(error)
        return errors

    def format_error(self, error_list: list[str]) -> str:
        """
        Format the list of validation errors into a message string.

        :param error_list: Non-empty list of error strings
        :return: Formatted error message
        """
        formatted_errors = "\n".join(f"- {msg}" for msg in error_list)
        return f"Errors detected:\n{formatted_errors}\n\nUse your tools to fix the errors."
