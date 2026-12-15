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
from email.message import EmailMessage
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pytest

# The Gmail packages are optional, so check them before importing the tool, as in the other optional tool tests.
pytest.importorskip("googleapiclient", reason="optional tool dependency is not installed")
pytest.importorskip("langchain_google_community", reason="optional tool dependency is not installed")

# The tool import follows the optional dependency checks.
# pylint: disable=wrong-import-position
from neuro_san_studio.coded_tools.gmail_attachment import ATTACHMENT_ROOT_ENV_VAR  # noqa: E402
from neuro_san_studio.coded_tools.gmail_attachment import GmailAttachment  # noqa: E402


class TestGmailAttachment(TestCase):
    """
    Tests for which files GmailAttachment agrees to attach.
    """

    def setUp(self) -> None:
        """
        Gives each test an attachment root holding a normal file, a .env file and a .git directory,
        with a secret file outside the root.
        """
        self.temp_dir: TemporaryDirectory = TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.temp_dir.cleanup)
        self.root: Path = Path(self.temp_dir.name, "root").resolve()
        (self.root / ".git").mkdir(parents=True)
        for name in ("network.hocon", ".env", ".git/config"):
            (self.root / name).write_text("{}", encoding="utf-8")
        self.outside_file: Path = Path(self.temp_dir.name, "secret.txt").resolve()
        self.outside_file.write_text("secret", encoding="utf-8")

        environ_patch = patch.dict(os.environ, {ATTACHMENT_ROOT_ENV_VAR: str(self.root)})
        environ_patch.start()
        self.addCleanup(environ_patch.stop)

    def test_attaches_file_inside_root(self) -> None:
        """
        A file inside the attachment root is attached.
        """
        email_message: EmailMessage = EmailMessage()
        # Skip __init__, which builds a real Gmail API client.
        gmail: GmailAttachment = GmailAttachment.__new__(GmailAttachment)
        gmail.attach_file_to_email(email_message, [str(self.root / "network.hocon")])

        self.assertEqual(len(list(email_message.iter_attachments())), 1)

    def test_refuses_file_outside_root(self) -> None:
        """
        A file outside the attachment root, given directly or with "..", is refused.
        """
        for path in (str(self.outside_file), str(self.root / ".." / "secret.txt")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                GmailAttachment.check_attachment_path(path)

    def test_refuses_hidden_file_and_hidden_directory(self) -> None:
        """
        A hidden file, or a file inside a hidden directory, is refused even inside the attachment root.
        """
        for name in (".env", ".git/config"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                GmailAttachment.check_attachment_path(str(self.root / name))

    def test_refuses_symbolic_link_to_hidden_file(self) -> None:
        """
        A normally named symbolic link to a hidden file is refused, since the check is on the resolved path.
        """
        os.symlink(self.root / ".env", self.root / "notes.txt")
        with self.assertRaises(ValueError):
            GmailAttachment.check_attachment_path(str(self.root / "notes.txt"))

    def test_defaults_to_working_directory(self) -> None:
        """
        Without GMAIL_ATTACHMENT_ROOT, the working directory is the attachment root.
        """
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        with patch.dict(os.environ, {ATTACHMENT_ROOT_ENV_VAR: ""}):
            GmailAttachment.check_attachment_path("network.hocon")
            with self.assertRaises(ValueError):
                GmailAttachment.check_attachment_path(str(self.outside_file))
