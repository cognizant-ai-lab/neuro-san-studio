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

from unittest import TestCase

from neuro_san_studio.agent_network_designer.common.agent_name_guard import AgentNameGuard


class TestAgentNameGuard(TestCase):
    """
    Tests for AgentNameGuard, the agent name rule the editor's tools and the save-time validator share.
    """

    def test_accepts_letters_digits_underscores_and_hyphens(self) -> None:
        """
        A name made only of the allowed characters is valid.
        """
        for name in ["front_man", "billing-helper", "Agent2"]:
            with self.subTest(name=name):
                self.assertIsNone(AgentNameGuard.agent_name_error(name))

    def test_refuses_other_characters_including_a_trailing_line_break(self) -> None:
        """
        A space, a double quote or a line break anywhere is refused. The trailing line break needs a full match,
        since the pattern's "$" alone also matches just before it.
        """
        for name in ["say hi", 'say "hi"', "help\ner", "helper\n"]:
            with self.subTest(name=name):
                self.assertIn("is not a valid agent name", AgentNameGuard.agent_name_error(name))

    def test_refuses_an_external_reference_with_its_own_message(self) -> None:
        """
        A served network path is refused with the message that says to reference it in a tools list instead.
        """
        self.assertIn("is an external network or MCP reference", AgentNameGuard.agent_name_error("/basic/music_nerd"))
