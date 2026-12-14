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

# This file is not a module of its own. The Dockerfiles APPEND it to the end of the installed
# langchain_anthropic/middleware/anthropic_tools.py, unlike deploy/disabled_shell_tool.py, which replaces
# a whole module. That module cannot be replaced: it also defines the State* middleware and
# AnthropicToolsState, which langchain_anthropic.middleware.file_search imports.

from typing import Any

# By the time this appended code runs, anthropic_tools has already defined its classes. Importing a name
# from the module itself here resolves against the partially initialized module in sys.modules, and it
# fails the build loudly if LangChain ever renames the class.
from langchain_anthropic.middleware.anthropic_tools import _FilesystemClaudeFileToolMiddleware


class DisabledFilesystemClaudeFileTool:  # pylint: disable=too-few-public-methods
    """
    Disables the LangChain Anthropic middleware that reads and writes real files.

    FilesystemClaudeTextEditorMiddleware and FilesystemClaudeMemoryMiddleware give an agent create, edit,
    delete and rename on the files under a root_path that comes from the agent network. The image's user
    owns /usr/local, so a root of "/" would let an agent rewrite installed code. Both classes call the
    constructor of their shared base class, _FilesystemClaudeFileToolMiddleware, which is replaced below.
    """

    @staticmethod
    def refuse_construction(_self: Any, *_args: Any, **_kwargs: Any) -> None:
        """
        Always refuses construction. Installed as the base class's __init__.

        :param _self: The instance that is not being constructed
        :param _args: Ignored positional arguments of the original constructor
        :param _kwargs: Ignored keyword arguments of the original constructor
        """
        raise RuntimeError(
            "Filesystem Claude file tool middleware is disabled in this container image to prevent agents "
            "from modifying the container's files. See deploy/disabled_anthropic_filesystem_tools.py in "
            "neuro-san-studio."
        )


_FilesystemClaudeFileToolMiddleware.__init__ = DisabledFilesystemClaudeFileTool.refuse_construction
