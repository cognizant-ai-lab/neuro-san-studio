# Copyright © 2026 Cognizant Technology Solutions Corp, www.cognizant.com.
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

from neuro_san.internals.validation.network.abstract_network_validator import AbstractNetworkValidator

from neuro_san_studio.agent_network_designer.common.agent_name_guard import AgentNameGuard


class AgentNameNetworkValidator(AbstractNetworkValidator):
    """
    Validator that checks every agent name in a designer network definition with AgentNameGuard.

    The editor's tools apply the same rule when they create or rename an agent. A definition can also arrive whole
    in the request, without going through those tools, so the designer runs this validator on every save as well.

    neuro-san's ToolNameNetworkValidator checks the same pattern, but it also reads each agent's "name" field,
    which a designer definition does not have.
    """

    def validate_name_to_spec_dict(self, name_to_spec: dict[str, Any]) -> list[str]:
        """
        Check each agent name with AgentNameGuard. AbstractNetworkValidator.validate calls this override.

        :param name_to_spec: The agent name -> agent spec dictionary to validate
        :return: One error string for each invalid agent name, empty if all are valid
        """
        errors: list[str] = []
        for agent_name in name_to_spec.keys():
            error: str | None = AgentNameGuard.agent_name_error(agent_name)
            if error is not None:
                errors.append(error)
        return errors
