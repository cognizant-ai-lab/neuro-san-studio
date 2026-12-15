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

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import IsolatedAsyncioTestCase

from coded_tools.agent_network_test_generator.persist_test_fixture import PersistTestFixture


class TestPersistTestFixture(IsolatedAsyncioTestCase):
    """
    Tests for where PersistTestFixture writes a fixture.
    """

    def setUp(self) -> None:
        """
        Runs each test in an empty working directory, since the tool writes under tests/fixtures/ from there.
        """
        self.temp_dir: TemporaryDirectory = TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.temp_dir.cleanup)
        self.work_dir: Path = Path(self.temp_dir.name, "work")
        self.work_dir.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work_dir)
        self.args: dict[str, Any] = {"test_fixture": {"agent": "basic/net"}, "file_name": "case"}

    async def test_writes_fixture_under_agent_directory(self) -> None:
        """
        A fixture is written to tests/fixtures/<agent name>/.
        """
        result: str = await PersistTestFixture().async_invoke(self.args, {"target_agent_name": "basic/net"})

        self.assertIn("successfully saved", result)
        self.assertTrue((self.work_dir / "tests/fixtures/basic/net/case.hocon").is_file())

    async def test_refuses_agent_name_that_leaves_fixtures_directory(self) -> None:
        """
        An agent name in sly_data that climbs out of tests/fixtures/ is refused, and nothing is written.
        """
        sly_data: dict[str, Any] = {"target_agent_name": "../../../escaped"}

        result: str = await PersistTestFixture().async_invoke(self.args, sly_data)

        self.assertTrue(result.startswith("Error:"))
        self.assertFalse(Path(self.temp_dir.name, "escaped").exists())

    async def test_refuses_absolute_agent_name_from_fixture(self) -> None:
        """
        An absolute agent name taken from the fixture itself is refused, and nothing is written.
        """
        escaped: Path = Path(self.temp_dir.name, "escaped")
        args: dict[str, Any] = {"test_fixture": {"agent": str(escaped)}, "file_name": "case"}

        result: str = await PersistTestFixture().async_invoke(args, {})

        self.assertTrue(result.startswith("Error:"))
        self.assertFalse(escaped.exists())
