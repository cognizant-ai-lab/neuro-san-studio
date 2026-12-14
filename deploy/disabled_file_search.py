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

from langchain.agents.middleware.types import AgentMiddleware


class FilesystemFileSearchMiddleware(AgentMiddleware):
    """
    Stand-in for the LangChain file search middleware that refuses to be instantiated.

    This file replaces langchain.agents.middleware.file_search inside the Docker images. The Dockerfiles copy
    it over the installed file_search.py so that no agent network can give an agent glob and grep access to
    the container's files via FilesystemFileSearchMiddleware. Its root_path comes from the agent network, so
    a root of "/" would expose every readable file, including /proc/self/environ and its API keys.

    The module cannot simply be deleted: langchain/agents/middleware/__init__.py imports this name, and that
    package is also where middleware we do use (e.g. PIIMiddleware) lives. So the name stays importable, but
    this class refuses to be constructed. See also deploy/disabled_shell_tool.py.
    """

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        """
        Always refuses construction.

        :param _args: Ignored positional arguments of the original constructor
        :param _kwargs: Ignored keyword arguments of the original constructor
        """
        raise RuntimeError(
            "FilesystemFileSearchMiddleware is disabled in this container image to prevent agents from "
            "reading the container's files. See deploy/disabled_file_search.py in neuro-san-studio."
        )
