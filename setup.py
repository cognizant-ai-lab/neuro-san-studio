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

from setuptools import setup
from setuptools.command.build_py import build_py

# Per https://ianhopkinson.org.uk/2022/02/understanding-setup-py-setup-cfg-and-pyproject-toml-in-python/
# a minimal setup.py file to get other tools happy with the pyproject.toml
#
# If you are looking for a way to bump versions in code, this is now handled
# at GitHub tag time via mechanisms specified in the pyproject.toml file.


class ExcludingBuildPy(build_py):
    """
    A build_py command that leaves specific modules out of the built distribution.

    The exclude-package-data setting in pyproject.toml only keeps these files from being picked up
    as package data. It does not apply to Python modules found within a package, so modules are
    filtered here as well. Both are needed. The sdist counterpart of this exclusion is in MANIFEST.in,
    and the container counterpart is in deploy/Dockerfile and deploy/Dockerfile.py314t.
    """

    # (package, module) pairs that are not part of any distribution:
    #   - copyist: the experimental/copy_cat network will specifically fail when installed from a package.
    #     This is on purpose.
    #   - anthropic_code_execution: excluded because it writes downloaded files to the local filesystem.
    EXCLUDED_MODULES: set[tuple[str, str]] = {
        ("coded_tools.experimental.copy_cat", "copyist"),
        ("neuro_san_studio.coded_tools", "anthropic_code_execution"),
    }

    def find_package_modules(self, package: str, package_dir: str) -> list[tuple[str, str, str]]:
        """
        Override of build_py.find_package_modules() that drops any excluded modules.

        :param package: The dotted name of the package whose modules are being found
        :param package_dir: The directory of that package
        :return: A list of (package, module, filename) tuples for the modules to build
        """
        modules: list[tuple[str, str, str]] = super().find_package_modules(package, package_dir)
        return [entry for entry in modules if (entry[0], entry[1]) not in self.EXCLUDED_MODULES]


if __name__ == "__main__":
    setup(cmdclass={"build_py": ExcludingBuildPy})
