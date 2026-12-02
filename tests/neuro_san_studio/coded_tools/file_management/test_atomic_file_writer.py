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
import stat as stat_module
import tempfile
from functools import partial
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from neuro_san_studio.coded_tools.file_management.atomic_file_writer import AtomicFileWriter
from neuro_san_studio.coded_tools.file_management.path_not_allowed_error import PathNotAllowedError


class TestAtomicFileWriter(TestCase):
    """
    Unit tests for AtomicFileWriter, run against a real temp directory.

    Each test checks that the target ends up either fully written or untouched, and that no temp file is
    left behind.
    """

    def setUp(self) -> None:
        """
        Create a temp directory and an empty list for the metadata callback's calls.
        """
        self.tmpdir: tempfile.TemporaryDirectory = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.tmp_root: Path = Path(self.tmpdir.name).resolve()
        self.hook_calls: list[tuple[Path, bool]] = []

    def tearDown(self) -> None:
        """
        Remove the temp directory.
        """
        self.tmpdir.cleanup()

    # ---------------------------------------------------------------- helpers

    def _write(self, file_path: Path, content: bytes, overwrite: bool) -> bool:
        """
        Write through AtomicFileWriter with a callback that records each call in self.hook_calls.

        :param file_path: The target path.
        :param content: The bytes to write.
        :param overwrite: True to replace an existing file.
        :return: The writer's 'created' result.
        """
        record_call: partial = partial(self._record_hook_call, self.hook_calls, file_path)
        return AtomicFileWriter.write(file_path, content, overwrite, record_call)

    @staticmethod
    def _record_hook_call(calls: list[tuple[Path, bool]], file_path: Path, tmp_path: Path) -> None:
        """
        Record the temp path the writer passed, and whether the target existed at that moment.

        :param calls: The list that collects the calls.
        :param file_path: The target path of the write.
        :param tmp_path: The temp path the writer passed to the callback.
        """
        calls.append((tmp_path, file_path.exists()))

    @staticmethod
    def _set_mode(mode: int, tmp_path: Path) -> None:
        """
        Set the temp file's permission bits.

        :param mode: The permission bits to set.
        :param tmp_path: The temp path the writer passed to the callback.
        """
        os.chmod(tmp_path, mode)

    @staticmethod
    def _record_mode(modes: list[int], tmp_path: Path) -> None:
        """
        Record the temp file's permission bits as the callback sees them.

        :param modes: The list that collects the modes.
        :param tmp_path: The temp path the writer passed to the callback.
        """
        modes.append(stat_module.S_IMODE(tmp_path.stat().st_mode))

    def _temp_mode(self, create_mode: int | None) -> int:
        """
        Write a file under umask 022 and return the temp file's mode when the callback runs.

        :param create_mode: The create_mode to pass, or None to use the writer's default.
        :return: The temp file's permission bits after the content was written.
        """
        modes: list[int] = []
        record_mode: partial = partial(self._record_mode, modes)
        path: Path = self.tmp_root / "mode.txt"
        old_umask: int = os.umask(0o022)
        try:
            if create_mode is None:
                AtomicFileWriter.write(path, b"x", False, record_mode)
            else:
                AtomicFileWriter.write(path, b"x", False, record_mode, create_mode)
        finally:
            os.umask(old_umask)
        self.assertEqual(len(modes), 1)
        return modes[0]

    @staticmethod
    def _fail_metadata(tmp_path: Path) -> None:
        """
        Fail the way a refused chmod() would.

        :param tmp_path: The temp path the writer passed to the callback.
        :raises PermissionError: Always.
        """
        raise PermissionError(f"Operation not permitted: '{tmp_path}'")

    # ------------------------------------------------------------------ write

    def test_write_creates_new_file(self) -> None:
        """
        Tests that a new file gets the content, is reported as created, and that the callback ran on a temp
        file in the same directory before the install.
        """
        path: Path = self.tmp_root / "new.txt"
        created: bool = self._write(path, b"hello", False)
        self.assertTrue(created)
        self.assertEqual(path.read_bytes(), b"hello")
        self.assertEqual(len(self.hook_calls), 1)
        tmp_path, target_existed = self.hook_calls[0]
        self.assertEqual(tmp_path.parent, self.tmp_root)
        self.assertFalse(target_existed)
        self.assertEqual(os.listdir(self.tmp_root), ["new.txt"])

    def test_write_keeps_bytes_exact(self) -> None:
        """
        Tests that the bytes land unchanged, including "\\n" and "\\r\\n", which a text-mode write on
        Windows would change.
        """
        path: Path = self.tmp_root / "data.bin"
        content: bytes = b"a\nb\r\nc\x00\xff"
        self._write(path, content, False)
        self.assertEqual(path.read_bytes(), content)

    def test_write_long_target_name_succeeds(self) -> None:
        """
        Tests that a target whose name is close to the 255-byte name limit is written, which fails when the
        temp name repeats the target's name.
        """
        path: Path = self.tmp_root / ("a" * 240)
        created: bool = self._write(path, b"x", False)
        self.assertTrue(created)
        self.assertEqual(path.read_bytes(), b"x")
        self.assertEqual(os.listdir(self.tmp_root), [path.name])

    def test_write_overwrite_replaces_existing_file(self) -> None:
        """
        Tests that overwrite=True replaces an existing file and reports it as not created.
        """
        path: Path = self.tmp_root / "existing.txt"
        path.write_bytes(b"old")
        created: bool = self._write(path, b"new", True)
        self.assertFalse(created)
        self.assertEqual(path.read_bytes(), b"new")
        self.assertEqual(os.listdir(self.tmp_root), ["existing.txt"])

    def test_write_without_overwrite_keeps_existing_file(self) -> None:
        """
        Tests that overwrite=False refuses at install time to replace a file that exists, as when it appeared
        after the caller's checks.
        """
        path: Path = self.tmp_root / "raced.txt"
        path.write_bytes(b"first writer")
        with self.assertRaises(ValueError) as context:
            self._write(path, b"second writer", False)
        self.assertIn("file_already_exists", str(context.exception))
        self.assertEqual(path.read_bytes(), b"first writer")
        self.assertEqual(os.listdir(self.tmp_root), ["raced.txt"])

    def test_write_installs_metadata_set_by_callback(self) -> None:
        """
        Tests that the mode the callback sets on the temp file is the mode of the installed file.
        """
        path: Path = self.tmp_root / "private.txt"
        old_umask: int = os.umask(0o022)
        try:
            AtomicFileWriter.write(path, b"x", False, partial(self._set_mode, 0o600))
        finally:
            os.umask(old_umask)
        self.assertEqual(stat_module.S_IMODE(path.stat().st_mode), 0o600)

    def test_write_default_create_mode_follows_umask(self) -> None:
        """
        Tests that by default the temp file gets 0o666 filtered by the umask, as a plain open() would.
        """
        self.assertEqual(self._temp_mode(None), 0o644)

    def test_write_private_create_mode_keeps_content_private(self) -> None:
        """
        Tests that create_mode 0o600 makes the temp file private while it holds the content, before the
        callback sets the final mode.
        """
        self.assertEqual(self._temp_mode(0o600), 0o600)

    def test_write_callback_failure_raises_write_error_and_cleans_up(self) -> None:
        """
        Tests that a failing callback surfaces as write_error and leaves neither the target nor a temp file.
        """
        path: Path = self.tmp_root / "fail.txt"
        with self.assertRaises(ValueError) as context:
            AtomicFileWriter.write(path, b"x", False, self._fail_metadata)
        self.assertIn("write_error", str(context.exception))
        self.assertEqual(os.listdir(self.tmp_root), [])

    def test_write_swapped_parent_refused(self) -> None:
        """
        Tests that a parent directory replaced by a symlink after the access check is refused.
        """
        real_dir: Path = self.tmp_root / "sub"
        real_dir.mkdir()
        elsewhere: Path = self.tmp_root / "elsewhere"
        elsewhere.mkdir()
        authorized_path: Path = real_dir / "out.txt"
        real_dir.rmdir()
        real_dir.symlink_to(elsewhere)
        with self.assertRaises(PathNotAllowedError) as context:
            self._write(authorized_path, b"x", False)
        self.assertIn("path_not_allowed", str(context.exception))
        self.assertEqual(os.listdir(elsewhere), [])
        self.assertEqual(self.hook_calls, [])

    def test_write_without_hard_links_fails_closed(self) -> None:
        """
        Tests that overwrite=False fails as write_error, instead of falling back to a replace, when the
        filesystem has no hard links.
        """
        path: Path = self.tmp_root / "no_links.txt"
        with patch("neuro_san_studio.coded_tools.file_management.atomic_file_writer.os.link") as mock_link:
            mock_link.side_effect = OSError("Operation not supported")
            with self.assertRaises(ValueError) as context:
                self._write(path, b"x", False)
        self.assertIn("write_error", str(context.exception))
        self.assertEqual(os.listdir(self.tmp_root), [])

    def test_write_failed_replace_raises_write_error_and_cleans_up(self) -> None:
        """
        Tests that a failing os.replace() surfaces as write_error, keeps the old file and removes the temp file.
        """
        path: Path = self.tmp_root / "fail.txt"
        path.write_bytes(b"old")
        with patch("neuro_san_studio.coded_tools.file_management.atomic_file_writer.os.replace") as mock_replace:
            mock_replace.side_effect = OSError("disk full")
            with self.assertRaises(ValueError) as context:
                self._write(path, b"new", True)
        self.assertIn("write_error", str(context.exception))
        self.assertEqual(path.read_bytes(), b"old")
        self.assertEqual(os.listdir(self.tmp_root), ["fail.txt"])

    def test_write_read_only_directory_raises_write_error(self) -> None:
        """
        Tests that a directory the process cannot write to surfaces as write_error.
        """
        locked_dir: Path = self.tmp_root / "locked"
        locked_dir.mkdir()
        os.chmod(locked_dir, 0o500)  # r-x only, so the temp file cannot be created
        try:
            with self.assertRaises(ValueError) as context:
                self._write(locked_dir / "file.txt", b"x", False)
            self.assertIn("write_error", str(context.exception))
        finally:
            os.chmod(locked_dir, 0o700)
