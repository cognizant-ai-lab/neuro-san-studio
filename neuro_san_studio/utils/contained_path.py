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

from pathlib import Path


class ContainedPath:  # pylint: disable=too-few-public-methods
    """
    Keeps a path that a coded tool receives from an LLM or from sly_data inside the directory it belongs to.
    """

    @staticmethod
    def resolve_within(root: str | Path, path: str | Path) -> Path:
        """
        Resolves a path against a root directory and checks that the result stays inside that root.

        A relative path is taken from the root, and an absolute path is used as is. The path is fully resolved
        before the check, so "..", an absolute path elsewhere, and a symbolic link pointing out of the root are all
        refused. The path does not need to exist.

        :param root: The directory the path must stay inside
        :param path: The path to check, relative to the root or absolute
        :return: The resolved absolute path, inside the root
        :raises ValueError: When the resolved path is outside the root
        """
        resolved_root: Path = Path(root).resolve()
        resolved_path: Path = (resolved_root / path).resolve()
        if not resolved_path.is_relative_to(resolved_root):
            raise ValueError(f"Path '{path}' is outside the allowed directory '{resolved_root}'")
        return resolved_path
