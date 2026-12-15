#!/bin/bash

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

# Build-time script, run by the Dockerfiles, that disables the LangChain middleware
# that gives an agent shell or file access to the container:
# - Replaces langchain's shell_tool.py and file_search.py modules with
#   disabled_shell_tool.py and disabled_file_search.py.
# - Appends disabled_anthropic_filesystem_tools.py to langchain_anthropic's
#   anthropic_tools.py module, which also holds middleware that is still used.
# - Runs check_disabled_middleware.py, which fails the build if any of the disabled
#   classes can still be constructed.
# See those files for why the modules are stubbed rather than deleted.
#
# The script fails, and so fails the build, if LangChain ever moves a module,
# rather than silently leaving it in place.
#
# Usage: disable_middleware.sh <STUB_DIR>
#   STUB_DIR is the directory holding the disabled_*.py and check_disabled_middleware.py files.
#   It must use the same python that the server runs with, so run it after the
#   dependencies are installed and the venv (if any) is on the PATH.

set -o errexit
set -o nounset
set -o pipefail

function disable_langchain_middleware() {
    local stub_dir="$1"

    local langchain_middleware
    langchain_middleware="$(python -c 'import pathlib, langchain; print(pathlib.Path(langchain.__file__).parent / "agents" / "middleware")')"

    test -f "${langchain_middleware}/shell_tool.py"
    test -f "${langchain_middleware}/file_search.py"

    mv "${stub_dir}/disabled_shell_tool.py" "${langchain_middleware}/shell_tool.py"
    mv "${stub_dir}/disabled_file_search.py" "${langchain_middleware}/file_search.py"
    rm --force "${langchain_middleware}"/__pycache__/shell_tool.*.pyc \
        "${langchain_middleware}"/__pycache__/file_search.*.pyc
    echo "Disabled langchain shell_tool and file_search middleware in ${langchain_middleware}"
}

function disable_anthropic_middleware() {
    local stub_dir="$1"

    local anthropic_middleware
    anthropic_middleware="$(python -c 'import pathlib, langchain_anthropic; print(pathlib.Path(langchain_anthropic.__file__).parent / "middleware")')"

    test -f "${anthropic_middleware}/anthropic_tools.py"

    printf '\n' >> "${anthropic_middleware}/anthropic_tools.py"
    cat "${stub_dir}/disabled_anthropic_filesystem_tools.py" >> "${anthropic_middleware}/anthropic_tools.py"
    rm --force "${anthropic_middleware}"/__pycache__/anthropic_tools.*.pyc
    echo "Disabled langchain_anthropic filesystem middleware in ${anthropic_middleware}"
}

function disable_middleware_main() {
    if [ "$#" -ne 1 ] || [ ! -d "$1" ]
    then
        echo "Usage: disable_middleware.sh <STUB_DIR>" >&2
        exit 1
    fi
    local stub_dir="$1"

    disable_langchain_middleware "${stub_dir}"
    disable_anthropic_middleware "${stub_dir}"
    python "${stub_dir}/check_disabled_middleware.py"
}

disable_middleware_main "$@"
