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
"""
Tests for the attachments that SendGmailHoconHtml sends.
"""

import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest

# The Gmail packages are optional, so check them before importing the tool, as in the other optional tool tests.
pytest.importorskip("googleapiclient", reason="optional tool dependency is not installed")
pytest.importorskip("langchain_google_community", reason="optional tool dependency is not installed")

# The tool import follows the optional dependency checks.
# pylint: disable=wrong-import-position
from coded_tools.agent_network_architect.send_gmail_hocon_html import SendGmailHoconHtml  # noqa: E402


class TestSendGmailHoconHtml(TestCase):
    """
    Tests for the files SendGmailHoconHtml attaches when it is given no valid paths.
    """

    def test_falls_back_to_the_hocon_and_graph_of_a_subfolder_network(self) -> None:
        """
        The network's HOCON file and its graph, saved under the generator's flat file name, are both attached.
        """
        start_dir: str = os.getcwd()
        with TemporaryDirectory() as work_dir:
            os.makedirs(os.path.join(work_dir, "registries", "generated"))
            for path in ("registries/generated/my_network.hocon", "generated__my_network.html"):
                with open(os.path.join(work_dir, path), "w", encoding="utf-8") as file:
                    file.write("{}")

            # The fallback looks for both files in the working directory.
            os.chdir(work_dir)
            try:
                with patch("coded_tools.agent_network_architect.send_gmail_hocon_html.GmailAttachment") as gmail:
                    SendGmailHoconHtml().invoke(
                        {"to": ["someone@example.com"]}, {"agent_network_name": "generated/my_network"}
                    )
            finally:
                os.chdir(start_dir)

        send: MagicMock = gmail.return_value.gmail_send_message_with_attachment
        self.assertEqual(
            ["registries/generated/my_network.hocon", "generated__my_network.html"],
            send.call_args.kwargs.get("attachment_paths"),
        )
