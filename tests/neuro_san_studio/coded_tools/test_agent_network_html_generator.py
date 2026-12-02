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
"""
Tests for the graph that agent_network_html_generator draws for an agent network.
"""

import os
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase
from unittest.mock import patch

from pyvis.network import Network

from neuro_san_studio.coded_tools.agent_network_html_generator import AgentNetworkHtmlGenerator
from neuro_san_studio.coded_tools.agent_network_html_generator import generate_html


class TestAgentNetworkHtmlGenerator(TestCase):
    """
    Tests for the nodes and edges of the generated graph.
    """

    @staticmethod
    def draw(network_dict: dict[str, Any]) -> Network:
        """
        Build the graph for a network without writing or opening the HTML file.

        :param network_dict: The agent network, as restored from its HOCON file
        :return: The pyvis network that generate_html would have shown
        """
        with patch.object(Network, "show", autospec=True) as show:
            generate_html("my_network", network_dict)
        return show.call_args.args[0]

    @staticmethod
    def edges_of(net: Network) -> list[tuple[str, str]]:
        """
        List the edges of a graph as (from, to) pairs.

        :param net: The pyvis network to read
        :return: One (from, to) pair per edge, in the order the edges were added
        """
        edges: list[tuple[str, str]] = []
        for edge in net.get_edges():
            edges.append((edge.get("from"), edge.get("to")))
        return edges

    def test_adds_one_node_for_each_tool_defined_outside_the_network(self) -> None:
        """
        Another network or an MCP server in a tools list gets one gray node, and every caller gets an edge to it.
        """
        network_dict: dict[str, Any] = {
            "tools": [
                {
                    "name": "front_man",
                    "tools": ["helper", "/other_network", "http://localhost:8000/mcp"],
                },
                {
                    "name": "helper",
                    "tools": ["/other_network"],
                },
            ],
        }

        net: Network = self.draw(network_dict)

        self.assertEqual(["front_man", "helper", "/other_network", "http://localhost:8000/mcp"], net.get_nodes())
        self.assertEqual("#4169E1", net.get_node("helper").get("color"))
        self.assertEqual("#696969", net.get_node("/other_network").get("color"))
        self.assertEqual("#696969", net.get_node("http://localhost:8000/mcp").get("color"))
        self.assertEqual(1, net.get_node("/other_network").get("level"))
        self.assertEqual(1, net.get_node("http://localhost:8000/mcp").get("level"))
        expected_edges: list[tuple[str, str]] = [
            ("front_man", "helper"),
            ("front_man", "/other_network"),
            ("front_man", "http://localhost:8000/mcp"),
            ("helper", "/other_network"),
        ]
        self.assertEqual(expected_edges, self.edges_of(net))

    def test_places_tool_called_from_a_network_with_no_root_below_its_caller(self) -> None:
        """
        In a network where every agent is called by another, an outside tool sits one level below its caller.
        """
        network_dict: dict[str, Any] = {
            "tools": [
                {
                    "name": "first",
                    "tools": ["second"],
                },
                {
                    "name": "second",
                    "tools": ["first", "/other_network"],
                },
            ],
        }

        net: Network = self.draw(network_dict)

        caller_level: int = net.get_node("second").get("level")
        self.assertEqual(caller_level + 1, net.get_node("/other_network").get("level"))
        self.assertIn(("second", "/other_network"), self.edges_of(net))

    def test_get_html_file_name_puts_folders_in_the_file_name(self) -> None:
        """
        Each "/" in a network name becomes "__", and a leading or trailing "/" is dropped.
        """
        cases: list[tuple[str, str]] = [
            ("my_network", "my_network.html"),
            ("tools/you_search", "tools__you_search.html"),
            ("generated/team/my_network", "generated__team__my_network.html"),
            ("/tools/you_search", "tools__you_search.html"),
        ]
        for agent_name, expected in cases:
            with self.subTest(agent_name=agent_name):
                self.assertEqual(expected, AgentNetworkHtmlGenerator.get_html_file_name(agent_name))

    def test_invoke_saves_and_opens_a_subfolder_network_as_one_file(self) -> None:
        """
        A network in a registries subfolder is saved, opened and reported under the same flat file name.
        """
        start_dir: str = os.getcwd()
        with TemporaryDirectory() as work_dir:
            os.makedirs(os.path.join(work_dir, "registries", "tools"))
            hocon_path: str = os.path.join(work_dir, "registries", "tools", "my_network.hocon")
            with open(hocon_path, "w", encoding="utf-8") as hocon_file:
                hocon_file.write('{"tools": [{"name": "front_man", "tools": ["/other_network"]}]}')

            # invoke reads the registries folder from the working directory.
            os.chdir(work_dir)
            try:
                with (
                    patch.object(Network, "show", autospec=True) as show,
                    patch("neuro_san_studio.coded_tools.agent_network_html_generator.webbrowser") as browser,
                ):
                    result: str = AgentNetworkHtmlGenerator().invoke({"agent_name": "tools/my_network"}, {})
            finally:
                os.chdir(start_dir)

        self.assertEqual("tools__my_network.html", show.call_args.args[1])
        browser.get.return_value.open.assert_called_once_with("tools__my_network.html")
        self.assertEqual("tools__my_network.html was successfully generated.", result)
