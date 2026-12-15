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
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

from coded_tools.agent_network_test_generator.read_agent_network import ReadAgentNetwork

RESTORER_PATH: str = "coded_tools.agent_network_test_generator.read_agent_network.AgentNetworkRestorer"


class TestReadAgentNetwork(IsolatedAsyncioTestCase):
    """
    Tests for which HOCON files ReadAgentNetwork agrees to read.
    """

    async def test_reads_network_inside_registries(self) -> None:
        """
        A path inside registries/, with or without the "registries/" prefix, is read and names the network.
        """
        agent_network: MagicMock = MagicMock()
        agent_network.get_config.return_value = {"tools": [{"name": "front_man"}]}
        sly_data: dict[str, Any] = {}

        with patch(RESTORER_PATH) as restorer_class:
            restorer_class.return_value.async_restore = AsyncMock(return_value=agent_network)
            result: dict[str, Any] = await ReadAgentNetwork().async_invoke(
                {"agent_network_hocon_file": "registries/basic/net.hocon"}, sly_data
            )

        restorer_class.return_value.async_restore.assert_awaited_once_with(file_reference="basic/net.hocon")
        self.assertEqual(result.get("agent_name"), "basic/net")
        self.assertEqual(sly_data.get("target_agent_name"), "basic/net")

    async def test_refuses_path_that_leaves_registries(self) -> None:
        """
        A path that climbs out of registries/ is refused before it is read, and sets no target agent name.
        """
        await self.assert_refused("../../etc/secrets.hocon")

    async def test_refuses_absolute_path(self) -> None:
        """
        An absolute path outside registries/ is refused before it is read.
        """
        await self.assert_refused("/etc/secrets.hocon")

    async def assert_refused(self, hocon_file: str) -> None:
        """
        Asserts that the tool refuses a HOCON file path without reading it or setting sly_data.

        :param hocon_file: The path to pass as agent_network_hocon_file
        """
        sly_data: dict[str, Any] = {}

        with patch(RESTORER_PATH) as restorer_class:
            result: str = await ReadAgentNetwork().async_invoke({"agent_network_hocon_file": hocon_file}, sly_data)

        self.assertTrue(result.startswith("Error:"))
        restorer_class.assert_not_called()
        self.assertNotIn("target_agent_name", sly_data)
