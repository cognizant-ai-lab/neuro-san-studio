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

import logging
import sys
import tempfile
from typing import Any

from langchain.agents.middleware import FilesystemFileSearchMiddleware
from langchain.agents.middleware import PIIMiddleware
from langchain.agents.middleware import ShellToolMiddleware
from langchain_anthropic.middleware import ClaudeBashToolMiddleware
from langchain_anthropic.middleware import FilesystemClaudeMemoryMiddleware
from langchain_anthropic.middleware import FilesystemClaudeTextEditorMiddleware
from langchain_anthropic.middleware import StateClaudeTextEditorMiddleware


class CheckDisabledMiddleware:  # pylint: disable=too-few-public-methods
    """
    Build-time check, run by the Dockerfiles, that the disabled LangChain middleware refuses construction.

    The imports above also check that the middleware packages still load, along with middleware that is
    still allowed. See deploy/disabled_shell_tool.py, deploy/disabled_file_search.py and
    deploy/disabled_anthropic_filesystem_tools.py.
    """

    @staticmethod
    def main() -> None:
        """
        Exits non-zero, failing the image build, when any disabled middleware can still be constructed.

        Only the stubs' RuntimeError counts as refused. Any other error, such as a TypeError because LangChain
        changed a constructor's arguments, propagates and also fails the build.
        """
        logging.basicConfig(level=logging.INFO)
        logger: logging.Logger = logging.getLogger(CheckDisabledMiddleware.__name__)

        # A real, empty directory, so that a stub that did not take effect has nothing to harm.
        root_path: str = tempfile.mkdtemp(prefix="check_disabled_middleware.")
        constructor_args: dict[type, dict[str, Any]] = {
            ShellToolMiddleware: {"workspace_root": root_path},
            ClaudeBashToolMiddleware: {"workspace_root": root_path},
            FilesystemFileSearchMiddleware: {"root_path": root_path},
            FilesystemClaudeTextEditorMiddleware: {"root_path": root_path},
            FilesystemClaudeMemoryMiddleware: {"root_path": root_path},
        }
        still_enabled: list[str] = []
        for middleware_class, kwargs in constructor_args.items():
            try:
                middleware_class(**kwargs)
                still_enabled.append(middleware_class.__name__)
            except RuntimeError:
                logger.info("%s refuses construction", middleware_class.__name__)

        if still_enabled:
            logger.error("Middleware that should be disabled can still be constructed: %s", still_enabled)
            sys.exit(1)

        # Construct middleware that must stay available, which also keeps their imports in use.
        PIIMiddleware("email")
        StateClaudeTextEditorMiddleware()
        logger.info("%s and %s remain available", PIIMiddleware.__name__, StateClaudeTextEditorMiddleware.__name__)


if __name__ == "__main__":
    CheckDisabledMiddleware.main()
