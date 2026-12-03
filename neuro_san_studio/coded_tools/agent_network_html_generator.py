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

import asyncio
import json
import logging
import os
import webbrowser
from collections import deque
from typing import Any
from typing import Dict

from neuro_san.interfaces.coded_tool import CodedTool
from neuro_san.internals.graph.persistence.agent_network_restorer import AgentNetworkRestorer
from pyvis.network import Network

logger = logging.getLogger(__name__)


class AgentNetworkHtmlGenerator(CodedTool):
    """
    CodedTool implementation which draw agent_network to html file
    """

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> str:
        """
        :param args: An argument dictionary whose keys are the parameters
            to the coded tool and whose values are the values passed for
            them by the calling agent.  This dictionary is to be treated as
            read-only.

            The argument dictionary expects the following keys:
                "agent_name"

        :param sly_data: A dictionary whose keys are defined by the agent
            hierarchy, but whose values are meant to be kept out of the
            chat stream.

            This dictionary is largely to be treated as read-only.
            It is possible to add key/value pairs to this dict that do not
            yet exist as a bulletin board, as long as the responsibility
            for which coded_tool publishes new entries is well understood
            by the agent chain implementation and the coded_tool
            implementation adding the data is not invoke()-ed more than
            once.

            Keys expected for this implementation are:
                "agent_name"
        :return: successful sent message ID or error message
        """

        # Try to get "agent_name" from args; if the corresponding HOCON file doesn't exist, fall back to sly_data.
        agent_name: str = args.get("agent_name")
        hocon_file = f"registries/{agent_name}.hocon"

        if not os.path.isfile(hocon_file):
            logger.debug("Cannot find agent network HOCON file for '%s' from args.", agent_name)
            logger.debug("Attempting to get 'agent_name' from sly_data instead.")
            agent_name = sly_data.get("agent_network_name")
            hocon_file = f"registries/{agent_name}.hocon"

        # Final validation: ensure agent_name is set and the file exists.
        if not agent_name or not os.path.isfile(hocon_file):
            return f"Error: HOCON file not found for agent '{agent_name}'. Expected at: registries/{agent_name}.hocon"

        logger.debug("Generating HTML file for %s", agent_name)

        # Create dict from hocon
        try:
            network_dict = AgentNetworkRestorer().restore("registries/" + agent_name + ".hocon").get_config()
        except FileNotFoundError as file_not_found_error:
            logger.error(file_not_found_error)
            return f"Trying to load {agent_name}.hocon: {file_not_found_error}."

        # Generate html
        generate_html(agent_name, network_dict)

        # Open it on chrome
        html_file: str = self.get_html_file_name(agent_name)
        webbrowser.get("open -a 'Google Chrome' %s").open(html_file)

        return f"{html_file} was successfully generated."

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> str:
        """Run invoke asynchronously."""
        return await asyncio.to_thread(self.invoke, args, sly_data)

    @staticmethod
    def get_html_file_name(agent_name: str) -> str:
        """
        Get the name of the HTML file that a network's graph is saved as in the working directory.

        A network in a registries subfolder, such as "tools/you_search", would need that folder in the
        working directory. So each "/" becomes "__" instead, which gives "tools__you_search.html".

        :param agent_name: The network's name, relative to the registries folder
        :return: The file name, with no folder in it
        """
        # One network calls another by its name with a leading "/", so a caller may pass the name that way
        return agent_name.strip("/").replace("/", "__") + ".html"

    @staticmethod
    def add_external_nodes(
        net: Network, agents: list[dict[str, Any]], defined_names: set[str], node_levels: dict[str, int]
    ) -> None:
        """
        Add a gray node for each tools entry that the network does not define.

        Such an entry names another network ("/name") or an MCP server URL. pyvis only draws an edge
        between two existing nodes, so each entry needs a node of its own.

        :param net: The graph to add the nodes to
        :param agents: The agents the network defines
        :param defined_names: The names of those agents
        :param node_levels: The hierarchy level of each name the level search reached
        """
        external_names: set[str] = set()
        for agent in agents:
            for tool_name in agent.get("tools", []):
                if tool_name in defined_names or tool_name in external_names:
                    continue
                external_names.add(tool_name)

                level: int | None = node_levels.get(tool_name)
                if level is None:
                    # The level search starts at the roots, so it misses an entry called only from a network
                    # with no root. Place it one level below its caller instead.
                    level = node_levels.get(agent.get("name")) + 1

                net.add_node(
                    tool_name,
                    label=tool_name,
                    # Gray for anything defined outside this network, dark enough for the white label to stay readable
                    color="#696969",
                    shape="box",
                    # A fixed width wraps a long URL instead of running into the next box.
                    widthConstraint={
                        "minimum": 180,
                        "maximum": 180,
                    },
                    heightConstraint={"minimum": 80},
                    title=f"{tool_name}\nDefined outside this network",
                    level=level,
                )


def generate_html(agent_name: str, network_dict: Dict[str, Any]):
    """
    Create a html file from a dictionary.

    :param network_dict: .

    :return: successful sent message ID or error statement
    """

    net = Network(height="1000px", width="100%", directed=True)  # Changed to directed for hierarchy

    # Set hierarchical layout options
    net.set_options(
        """
    var options = {
    "nodes": {
        "font": { "color": "#ffffff" },
        "borderWidth": 2
    },
    "layout": {
        "hierarchical": {
            "enabled": true,
            "direction": "UD",
            "sortMethod": "directed",
            "nodeSpacing": 200,
            "levelSeparation": 150
        }
    },
    "interaction": {
        "hover": true,
        "dragNodes": true
    },
    "physics": {
        "enabled": false,
        "hierarchicalRepulsion": {
            "nodeDistance": 120
        }
    }
    }
    """
    )

    # First, identify root nodes and build dependency graph
    tools = network_dict.get("tools", [])
    all_tools = {tool["name"] for tool in tools}

    # Build a tools dictionary for easy lookup
    tools_dict = {tool["name"]: tool for tool in tools}

    # Find which nodes are referenced as tools (have incoming edges)
    referenced_tools = set()
    for node in tools:
        if "tools" in node:
            referenced_tools.update(node["tools"])

    # Root nodes are those not referenced by others
    root_nodes = all_tools - referenced_tools

    # Calculate levels using BFS from root nodes
    def calculate_levels():
        levels = dict.fromkeys(root_nodes, 0)
        queue = deque(root_nodes)

        while queue:
            node_name = queue.popleft()
            next_level = levels.get(node_name) + 1
            for child in tools_dict.get(node_name, {}).get("tools", []):
                if child not in levels:
                    levels[child] = next_level
                    queue.append(child)

        # Preserve consecutive fallback levels for components unreachable from a root.
        fallback_level = max(levels.values(), default=-1) + 1
        for tool_name in all_tools:
            if tool_name not in levels:
                levels[tool_name] = fallback_level
                fallback_level += 1

        return levels

    node_levels = calculate_levels()

    # Add nodes with calculated levels and different color for roots
    for node in tools:
        node_name = node["name"]
        tooltip = json.dumps(node, indent=4)
        level = node_levels[node_name]

        # Force rectangular box-shaped nodes
        net.add_node(
            node_name,
            label=node_name,
            color="#4169E1",  # Royal blue for all nodes,
            shape="box",
            widthConstraint={"minimum": 180, "maximum": 200},
            heightConstraint={"minimum": 80},
            font={"multi": "html"},
            title=tooltip,
            level=level,  # Explicitly set calculated hierarchy level
        )

    # Edges can only join existing nodes, so first add a node for each tool defined outside the network
    AgentNetworkHtmlGenerator.add_external_nodes(net, tools, all_tools, node_levels)

    # Add edges
    for node in [n for n in network_dict.get("tools", []) if "tools" in n]:
        node_name = node["name"]
        tools = node["tools"]
        for tool in tools:
            net.add_edge(node_name, tool)

    # Show the graph
    net.show(AgentNetworkHtmlGenerator.get_html_file_name(agent_name), notebook=False)
