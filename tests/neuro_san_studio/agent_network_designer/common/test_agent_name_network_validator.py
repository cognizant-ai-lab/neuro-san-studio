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
from unittest import TestCase

from neuro_san_studio.agent_network_designer.common.agent_name_guard import AgentNameGuard
from neuro_san_studio.agent_network_designer.common.agent_name_network_validator import AgentNameNetworkValidator

# Agent names the editor's tools refuse: a space, a double quote, a trailing line break and a served network path.
INVALID_NAMES: list[str] = [
    "say hi",
    'say "hi"',
    "helper\n",
    "/basic/music_nerd",
]


class TestAgentNameNetworkValidator(TestCase):
    """
    Tests for AgentNameNetworkValidator.

    The definitions use the designer's shape: agent specs carry no "name" field, the agent name is only the key.
    """

    def test_valid_names_pass(self) -> None:
        """
        Names made of letters, digits, underscores and hyphens give no errors.
        """
        network_def: dict[str, Any] = {
            "front_man": {
                "instructions": "Route each request to the right helper.",
                "tools": ["billing-helper_2"],
            },
            "billing-helper_2": {
                "instructions": "Answer billing questions.",
                "tools": [],
            },
        }

        self.assertEqual(AgentNameNetworkValidator().validate(network_def), [])

    def test_reports_each_invalid_name_with_the_guard_message(self) -> None:
        """
        Each invalid name gets one error, in definition order, with the same message the editor's tools give.
        """
        network_def: dict[str, Any] = {
            "front_man": {
                "instructions": "Route each request to the right helper.",
                "tools": [],
            },
        }
        expected: list[str] = []
        for name in INVALID_NAMES:
            network_def[name] = {
                "instructions": "Answer billing questions.",
                "tools": [],
            }
            expected.append(AgentNameGuard.agent_name_error(name))

        self.assertEqual(AgentNameNetworkValidator().validate(network_def), expected)
