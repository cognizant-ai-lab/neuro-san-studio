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

# These imports are unused here, but all four are needed. langchain/agents/middleware/__init__.py does
#   from langchain.agents.middleware.shell_tool import (CodexSandboxExecutionPolicy, DockerExecutionPolicy,
#       HostExecutionPolicy, RedactionRule, ShellToolMiddleware)
# so dropping any one of them makes every "from langchain.agents.middleware import ..." fail with an
# ImportError, including the middleware we do use (e.g. PIIMiddleware). Re-exporting them adds no exposure:
# they are not AgentMiddleware, so they cannot be named as an agent's middleware, and dropping them here
# would not hide them anyway, since they stay importable from the private _execution and _redaction modules.
# pylint: disable=unused-import
from langchain.agents.middleware._execution import CodexSandboxExecutionPolicy  # noqa: F401
from langchain.agents.middleware._execution import DockerExecutionPolicy  # noqa: F401
from langchain.agents.middleware._execution import HostExecutionPolicy  # noqa: F401
from langchain.agents.middleware._redaction import RedactionRule  # noqa: F401

# pylint: enable=unused-import
from langchain.agents.middleware.types import AgentMiddleware


class ShellToolMiddleware(AgentMiddleware):
    """
    Stand-in for the LangChain shell middleware that refuses to be instantiated.

    This file replaces langchain.agents.middleware.shell_tool inside the Docker images. The Dockerfiles copy
    it over the installed shell_tool.py so that no agent network can give an agent shell access to the
    container via ShellToolMiddleware (or its subclass langchain_anthropic.middleware.ClaudeBashToolMiddleware).

    The module cannot simply be deleted: langchain/agents/middleware/__init__.py imports the names re-exported
    above, and that package is also where middleware we do use (e.g. PIIMiddleware) lives. So those names stay
    importable, but this class refuses to be constructed.
    """

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        """
        Always refuses construction.

        :param _args: Ignored positional arguments of the original constructor
        :param _kwargs: Ignored keyword arguments of the original constructor
        """
        raise RuntimeError(
            "ShellToolMiddleware is disabled in this container image to prevent agents from running "
            "shell commands. See deploy/disabled_shell_tool.py in neuro-san-studio."
        )
