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
from unittest import TestCase

from neuro_san_studio.utils.contained_path import ContainedPath


class TestContainedPath(TestCase):
    """
    Tests for ContainedPath.resolve_within.
    """

    def setUp(self) -> None:
        """
        Gives each test an empty root directory, with a sibling directory outside it.
        """
        self.temp_dir: TemporaryDirectory = TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.temp_dir.cleanup)
        self.root: Path = Path(self.temp_dir.name, "root").resolve()
        self.outside: Path = Path(self.temp_dir.name, "outside").resolve()
        self.root.mkdir()
        self.outside.mkdir()

    def test_relative_path_inside_root(self) -> None:
        """
        A relative path is resolved from the root, and need not exist.
        """
        self.assertEqual(ContainedPath.resolve_within(self.root, "basic/net.hocon"), self.root / "basic/net.hocon")

    def test_absolute_path_inside_root(self) -> None:
        """
        An absolute path inside the root is accepted.
        """
        inside: Path = self.root / "net.hocon"
        self.assertEqual(ContainedPath.resolve_within(self.root, inside), inside)

    def test_parent_reference_is_refused(self) -> None:
        """
        A path that climbs out of the root with ".." is refused.
        """
        with self.assertRaises(ValueError):
            ContainedPath.resolve_within(self.root, "../outside/net.hocon")

    def test_parent_reference_that_returns_is_accepted(self) -> None:
        """
        A ".." that stays inside the root is accepted.
        """
        self.assertEqual(ContainedPath.resolve_within(self.root, "basic/../net.hocon"), self.root / "net.hocon")

    def test_absolute_path_outside_root_is_refused(self) -> None:
        """
        An absolute path outside the root is refused.
        """
        with self.assertRaises(ValueError):
            ContainedPath.resolve_within(self.root, self.outside / "net.hocon")

    def test_symbolic_link_out_of_root_is_refused(self) -> None:
        """
        A symbolic link inside the root that points out of it is refused.
        """
        os.symlink(self.outside, self.root / "link")
        with self.assertRaises(ValueError):
            ContainedPath.resolve_within(self.root, "link/net.hocon")
