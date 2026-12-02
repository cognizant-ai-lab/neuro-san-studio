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

import asyncio
import os
import stat as stat_module
import tempfile
import time
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any
from unittest import TestCase
from unittest import skipUnless
from unittest.mock import patch

from neuro_san_studio.coded_tools.file_management.copy_file import COPY_FILE_HISTORY_KEY
from neuro_san_studio.coded_tools.file_management.copy_file import CopyFile
from neuro_san_studio.coded_tools.file_management.path_not_allowed_error import PathNotAllowedError


# One consolidated TestCase per source module means many test methods by design.
class TestCopyFile(TestCase):  # pylint: disable=too-many-public-methods
    """
    Unit tests for CopyFile, run against a real temp directory.

    Covers async_invoke end to end, plus the _check_source, _read_source and _copy helpers for cases that
    async_invoke cannot reach on its own.
    """

    # The size cap is patched down so the tests do not need a 10 MB file.
    SIZE_CAP_TARGET: str = "neuro_san_studio.coded_tools.file_management.copy_file.MAX_FILE_BYTES"

    # A fixed modification time, in nanoseconds, so the copy's can be compared exactly.
    SOURCE_MTIME_NS: int = 1_100_000_000_987_654_321

    def setUp(self) -> None:
        """
        Create the tool, an empty sly_data and a temp directory for the files.
        """
        self.tool: CopyFile = CopyFile()
        self.sly_data: dict[str, Any] = {}
        self.tmpdir: tempfile.TemporaryDirectory = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.tmp_root: Path = Path(self.tmpdir.name).resolve()

    def tearDown(self) -> None:
        """
        Remove the temp directory.
        """
        self.tmpdir.cleanup()

    # ---------------------------------------------------------------- helpers

    def _make_file(self, name: str, content: bytes) -> Path:
        """
        Write a file under the temp root.

        :param name: The file name, relative to the temp root.
        :param content: The bytes to write.
        :return: The file's absolute path.
        """
        path: Path = self.tmp_root / name
        path.write_bytes(content)
        return path

    def _copy_args(self, source: Path, destination: Path) -> dict[str, Any]:
        """
        Build the tool arguments for a copy with the temp root as the only allowed path.

        :param source: The source path.
        :param destination: The destination path.
        :return: The argument dictionary, which a test may extend.
        """
        return {
            "source_path": str(source),
            "destination_path": str(destination),
            "allowed_paths": [str(self.tmp_root)],
        }

    def _invoke(self, args: dict[str, Any]) -> dict[str, Any]:
        """
        Run async_invoke with self.sly_data.

        :param args: The tool arguments.
        :return: The tool's result.
        """
        return asyncio.run(self.tool.async_invoke(args, self.sly_data))

    def _assert_fails(self, args: dict[str, Any], error_type: str) -> str:
        """
        Assert that async_invoke raises a ValueError whose message starts with the given error type.

        :param args: The tool arguments.
        :param error_type: The expected message prefix, such as "path_not_allowed".
        :return: The error message.
        """
        with self.assertRaises(ValueError) as context:
            self._invoke(args)
        message: str = str(context.exception)
        self.assertTrue(message.startswith(f"{error_type}:"), message)
        return message

    @staticmethod
    def _mode(path: Path) -> int:
        """
        Return the permission bits of a file.

        :param path: The file to inspect.
        :return: The permission bits.
        """
        return stat_module.S_IMODE(path.stat().st_mode)

    @staticmethod
    def _record_temp_mode(modes: list[int], source_status: os.stat_result, tmp_path: Path) -> None:
        """
        Stand in for _copy_metadata and record the temp file's mode at the moment it holds the content.

        :param modes: The list that collects the modes.
        :param source_status: The source's stat result, which _copy passes and this stand-in ignores.
        :param tmp_path: The temp file the writer passed.
        """
        del source_status  # only the temp file's mode matters here
        modes.append(stat_module.S_IMODE(tmp_path.stat().st_mode))

    def _assert_source_changed(self, source: Path) -> None:
        """
        Assert that _read_source refuses the source as changed after the access check.

        :param source: The resolved source path.
        """
        with self.assertRaises(PathNotAllowedError) as context:
            self.tool._read_source(source)  # pylint: disable=protected-access
        self.assertTrue(str(context.exception).startswith("path_not_allowed:"), str(context.exception))

    # ----------------------------------------------------------- async_invoke

    def test_async_invoke_copies_file(self) -> None:
        """
        Tests that the destination gets the source's exact bytes, the source is unchanged, and the result
        reports the resolved paths, the size and the time.
        """
        content: bytes = b"\x00\xffbinary\r\nand text\n"
        source: Path = self._make_file("source.bin", content)
        destination: Path = self.tmp_root / "sub" / ".." / "copy.bin"
        result: dict[str, Any] = self._invoke(self._copy_args(source, destination))
        self.assertEqual((self.tmp_root / "copy.bin").read_bytes(), content)
        self.assertEqual(source.read_bytes(), content)
        self.assertEqual(result.get("source_path"), str(source))
        self.assertEqual(result.get("destination_path"), str(self.tmp_root / "copy.bin"))
        self.assertEqual(result.get("bytes_copied"), len(content))
        self.assertFalse(result.get("overwritten"))
        self.assertIsNotNone(datetime.fromisoformat(result.get("copied_at")).tzinfo)

    def test_async_invoke_existing_destination_needs_overwrite(self) -> None:
        """
        Tests that copying onto an existing file fails by default and replaces it with overwrite=True.
        """
        source: Path = self._make_file("source.txt", b"new")
        destination: Path = self._make_file("copy.txt", b"old")
        args: dict[str, Any] = self._copy_args(source, destination)
        message: str = self._assert_fails(args, "file_already_exists")
        self.assertIn("'overwrite'", message)
        self.assertEqual(destination.read_bytes(), b"old")

        args["overwrite"] = True
        result: dict[str, Any] = self._invoke(args)
        self.assertTrue(result.get("overwritten"))
        self.assertEqual(destination.read_bytes(), b"new")

    def test_async_invoke_none_overwrite_acts_as_false(self) -> None:
        """
        Tests that overwrite sent as None, as neuro-san does when the LLM leaves it out, acts as False.
        """
        source: Path = self._make_file("source.txt", b"new")
        destination: Path = self.tmp_root / "copy.txt"
        args: dict[str, Any] = self._copy_args(source, destination)
        args["overwrite"] = None
        result: dict[str, Any] = self._invoke(args)
        self.assertFalse(result.get("overwritten"))

        # The destination now exists, so overwrite=None must refuse to replace it.
        destination.write_bytes(b"old")
        self._assert_fails(args, "file_already_exists")
        self.assertEqual(destination.read_bytes(), b"old")

    def test_async_invoke_non_bool_overwrite_raises_invalid_input(self) -> None:
        """
        Tests that an overwrite value that is not a boolean raises invalid_input.
        """
        source: Path = self._make_file("source.txt", b"x")
        args: dict[str, Any] = self._copy_args(source, self.tmp_root / "copy.txt")
        args["overwrite"] = "yes"
        self._assert_fails(args, "invalid_input")
        self.assertFalse((self.tmp_root / "copy.txt").exists())

    def test_async_invoke_missing_destination_path_raises_invalid_input(self) -> None:
        """
        Tests that a missing destination_path raises invalid_input naming that argument.
        """
        source: Path = self._make_file("source.txt", b"x")
        args: dict[str, Any] = self._copy_args(source, self.tmp_root / "copy.txt")
        args["destination_path"] = " "
        message: str = self._assert_fails(args, "invalid_input")
        self.assertIn("'destination_path'", message)

    def test_async_invoke_omitted_allowed_paths_raises_invalid_input(self) -> None:
        """
        Tests that the copy refuses to run without the operator's allowed_paths.
        """
        source: Path = self._make_file("source.txt", b"x")
        args: dict[str, Any] = self._copy_args(source, self.tmp_root / "copy.txt")
        args.pop("allowed_paths")
        self._assert_fails(args, "invalid_input")
        self.assertFalse((self.tmp_root / "copy.txt").exists())

    def test_async_invoke_missing_source_outside_allowed_paths_denied(self) -> None:
        """
        Tests that a missing source outside allowed_paths gets path_not_allowed, not path_not_found.
        """
        args: dict[str, Any] = self._copy_args(Path("/definitely/not/here.txt"), self.tmp_root / "copy.txt")
        self._assert_fails(args, "path_not_allowed")

    def test_async_invoke_destination_outside_allowed_paths_denied(self) -> None:
        """
        Tests that a destination outside allowed_paths gets path_not_allowed, even when its parent is missing
        and even when the source is missing too.
        """
        source: Path = self._make_file("source.txt", b"x")
        outside: Path = Path("/definitely/not/here/copy.txt")
        self._assert_fails(self._copy_args(source, outside), "path_not_allowed")
        self._assert_fails(self._copy_args(self.tmp_root / "missing.txt", outside), "path_not_allowed")

    def test_async_invoke_existing_destination_outside_allowed_paths_denied(self) -> None:
        """
        Tests that an existing file outside allowed_paths gets path_not_allowed, not file_already_exists, and
        is left unchanged.
        """
        allowed: Path = self.tmp_root / "allowed"
        allowed.mkdir()
        source: Path = self._make_file("allowed/source.txt", b"x")
        destination: Path = self._make_file("outside.txt", b"keep")
        args: dict[str, Any] = self._copy_args(source, destination)
        args["allowed_paths"] = [str(allowed)]
        args["overwrite"] = True
        self._assert_fails(args, "path_not_allowed")
        self.assertEqual(destination.read_bytes(), b"keep")

    def test_async_invoke_missing_source_raises_path_not_found(self) -> None:
        """
        Tests that a missing source inside allowed_paths raises path_not_found.
        """
        args: dict[str, Any] = self._copy_args(self.tmp_root / "missing.txt", self.tmp_root / "copy.txt")
        self._assert_fails(args, "path_not_found")

    def test_async_invoke_directory_source_raises_is_a_directory(self) -> None:
        """
        Tests that a directory source raises is_a_directory.
        """
        source: Path = self.tmp_root / "folder"
        source.mkdir()
        self._assert_fails(self._copy_args(source, self.tmp_root / "copy"), "is_a_directory")

    def test_async_invoke_directory_destination_suggests_file_path(self) -> None:
        """
        Tests that a directory destination raises is_a_directory and suggests the file path inside it.
        """
        source: Path = self._make_file("source.txt", b"x")
        folder: Path = self.tmp_root / "folder"
        folder.mkdir()
        args: dict[str, Any] = self._copy_args(source, folder)
        args["overwrite"] = True
        message: str = self._assert_fails(args, "is_a_directory")
        self.assertIn(f"'{folder / 'source.txt'}'", message)
        self.assertEqual(os.listdir(folder), [])

    def test_async_invoke_missing_parent_raises_parent_not_found(self) -> None:
        """
        Tests that a destination whose parent directory is missing raises parent_not_found.
        """
        source: Path = self._make_file("source.txt", b"x")
        destination: Path = self.tmp_root / "missing" / "copy.txt"
        self._assert_fails(self._copy_args(source, destination), "parent_not_found")
        self.assertFalse(destination.parent.exists())

    def test_async_invoke_parent_is_a_file_raises_parent_not_a_directory(self) -> None:
        """
        Tests that a destination whose parent is a regular file raises parent_not_a_directory.
        """
        source: Path = self._make_file("source.txt", b"x")
        blocker: Path = self._make_file("blocker", b"x")
        self._assert_fails(self._copy_args(source, blocker / "copy.txt"), "parent_not_a_directory")

    def test_async_invoke_same_path_raises_same_file(self) -> None:
        """
        Tests that copying a file onto itself raises same_file, even with overwrite=True.
        """
        source: Path = self._make_file("source.txt", b"keep")
        args: dict[str, Any] = self._copy_args(source, source)
        args["overwrite"] = True
        self._assert_fails(args, "same_file")
        self.assertEqual(source.read_bytes(), b"keep")
        self.assertEqual(os.listdir(self.tmp_root), ["source.txt"])

    def test_async_invoke_second_name_for_source_raises_same_file(self) -> None:
        """
        Tests that a destination that is another name for the source file raises same_file.
        """
        source: Path = self._make_file("source.txt", b"keep")
        other_name: Path = self.tmp_root / "other_name.txt"
        os.link(source, other_name)
        args: dict[str, Any] = self._copy_args(source, other_name)
        args["overwrite"] = True
        self._assert_fails(args, "same_file")

    def test_async_invoke_source_over_size_cap_raises_file_too_large(self) -> None:
        """
        Tests that a source one byte over the size cap raises file_too_large and writes nothing.
        """
        source: Path = self._make_file("source.txt", b"x" * 65)
        destination: Path = self.tmp_root / "copy.txt"
        with patch(self.SIZE_CAP_TARGET, 64):
            self._assert_fails(self._copy_args(source, destination), "file_too_large")
        self.assertFalse(destination.exists())

    def test_async_invoke_source_at_size_cap_is_copied(self) -> None:
        """
        Tests that a source exactly at the size cap is copied.
        """
        source: Path = self._make_file("source.txt", b"x" * 64)
        with patch(self.SIZE_CAP_TARGET, 64):
            result: dict[str, Any] = self._invoke(self._copy_args(source, self.tmp_root / "copy.txt"))
        self.assertEqual(result.get("bytes_copied"), 64)

    def test_async_invoke_blocked_source_extension_denied(self) -> None:
        """
        Tests that a source with a blocked extension is denied.
        """
        source: Path = self._make_file(".env", b"SECRET=1")
        args: dict[str, Any] = self._copy_args(source, self.tmp_root / "copy.txt")
        args["blocked_file_extensions"] = [".env"]
        self._assert_fails(args, "path_not_allowed")
        self.assertFalse((self.tmp_root / "copy.txt").exists())

    def test_async_invoke_blocked_destination_extension_denied(self) -> None:
        """
        Tests that a destination with a blocked extension is denied, even when the source is allowed.
        """
        source: Path = self._make_file("source.txt", b"x")
        destination: Path = self.tmp_root / "copy.sh"
        args: dict[str, Any] = self._copy_args(source, destination)
        args["blocked_file_extensions"] = [".sh"]
        self._assert_fails(args, "path_not_allowed")
        self.assertFalse(destination.exists())

    def test_async_invoke_keeps_source_mode_and_times(self) -> None:
        """
        Tests that the copy gets the source's permission bits and access and modification times.
        """
        source: Path = self._make_file("source.txt", b"x")
        os.chmod(source, 0o640)
        # Reads leave a recent access time that is later than the file's other times alone (relatime), so
        # a background reader such as a file indexer cannot move it during the test.
        source_atime_ns: int = time.time_ns() + 3600 * 1_000_000_000
        os.utime(source, ns=(source_atime_ns, self.SOURCE_MTIME_NS))
        destination: Path = self.tmp_root / "copy.txt"
        old_umask: int = os.umask(0o022)
        try:
            self._invoke(self._copy_args(source, destination))
        finally:
            os.umask(old_umask)
        status: os.stat_result = destination.stat()
        self.assertEqual(stat_module.S_IMODE(status.st_mode), 0o640)
        self.assertEqual(status.st_atime_ns, source_atime_ns)
        self.assertEqual(status.st_mtime_ns, self.SOURCE_MTIME_NS)

    @skipUnless(os.name == "posix", "set-user-ID and set-group-ID are POSIX permission bits")
    def test_async_invoke_drops_setuid_and_setgid(self) -> None:
        """
        Tests that the copy keeps the source's other permission bits but not set-user-ID or set-group-ID.
        """
        source: Path = self._make_file("tool.sh", b"#!/bin/sh\n")
        os.chmod(source, 0o6755)
        if not self._mode(source) & stat_module.S_ISUID:
            self.skipTest("this filesystem does not keep set-user-ID")
        destination: Path = self.tmp_root / "copy.sh"
        self._invoke(self._copy_args(source, destination))
        self.assertEqual(self._mode(destination), 0o755)

    def test_async_invoke_overwrite_takes_source_mode(self) -> None:
        """
        Tests that an overwritten destination takes the source's mode, not the mode it had before.
        """
        source: Path = self._make_file("source.txt", b"new")
        os.chmod(source, 0o644)
        destination: Path = self._make_file("copy.txt", b"old")
        os.chmod(destination, 0o600)
        args: dict[str, Any] = self._copy_args(source, destination)
        args["overwrite"] = True
        self._invoke(args)
        self.assertEqual(self._mode(destination), 0o644)

    def test_async_invoke_records_destinations_in_history(self) -> None:
        """
        Tests that each copy's resolved destination lands in sly_data, deduped and in insertion order.
        """
        source: Path = self._make_file("source.txt", b"x")
        first: Path = self.tmp_root / "first.txt"
        second: Path = self.tmp_root / "second.txt"
        self._invoke(self._copy_args(source, first))
        self._invoke(self._copy_args(source, second))
        args: dict[str, Any] = self._copy_args(source, first)
        args["overwrite"] = True
        self._invoke(args)
        self.assertEqual(self.sly_data.get(COPY_FILE_HISTORY_KEY), [str(first), str(second)])

    def test_async_invoke_failed_copy_records_nothing(self) -> None:
        """
        Tests that a failed copy leaves the history untouched.
        """
        args: dict[str, Any] = self._copy_args(self.tmp_root / "missing.txt", self.tmp_root / "copy.txt")
        self._assert_fails(args, "path_not_found")
        self.assertNotIn(COPY_FILE_HISTORY_KEY, self.sly_data)

    def test_async_invoke_none_sly_data_tolerated(self) -> None:
        """
        Tests that sly_data=None, seen from some middleware paths, does not fail a finished copy.
        """
        source: Path = self._make_file("source.txt", b"x")
        destination: Path = self.tmp_root / "copy.txt"
        result: dict[str, Any] = asyncio.run(self.tool.async_invoke(self._copy_args(source, destination), None))
        self.assertEqual(result.get("bytes_copied"), 1)
        self.assertEqual(destination.read_bytes(), b"x")

    # ---------------------------------------------------------- _check_source

    @skipUnless(hasattr(os, "mkfifo"), "named pipes need os.mkfifo")
    def test_check_source_named_pipe_raises_not_a_regular_file(self) -> None:
        """
        Tests that a named pipe source raises not_a_regular_file instead of blocking on a read.
        """
        pipe: Path = self.tmp_root / "pipe"
        os.mkfifo(pipe)
        with self.assertRaises(ValueError) as context:
            self.tool._check_source(pipe)  # pylint: disable=protected-access
        self.assertTrue(str(context.exception).startswith("not_a_regular_file:"))

    # ---------------------------------------------------------- _read_source

    def test_read_source_refuses_file_over_size_cap(self) -> None:
        """
        Tests that the read itself enforces the size cap, for a file that grew after the size check.
        """
        source: Path = self._make_file("source.txt", b"x" * 65)
        with patch(self.SIZE_CAP_TARGET, 64):
            with self.assertRaises(ValueError) as context:
                self.tool._read_source(source)  # pylint: disable=protected-access
        self.assertTrue(str(context.exception).startswith("file_too_large:"))

    def test_read_source_swapped_for_symlink_refused(self) -> None:
        """
        Tests that a source replaced by a symlink after the access check is refused, not followed.
        """
        outside: Path = self._make_file("outside.txt", b"secret")
        source: Path = self.tmp_root / "source.txt"
        source.symlink_to(outside)
        self._assert_source_changed(source)

    def test_read_source_swapped_parent_refused(self) -> None:
        """
        Tests that a source whose directory was replaced by a symlink after the access check is refused.
        """
        (self.tmp_root / "outside").mkdir()
        self._make_file("outside/source.txt", b"secret")
        (self.tmp_root / "sub").symlink_to(self.tmp_root / "outside")
        self._assert_source_changed(self.tmp_root / "sub" / "source.txt")

    def test_check_opened_source_other_file_refused(self) -> None:
        """
        Tests that a source path that now names a different file than the one opened is refused.
        """
        source: Path = self._make_file("source.txt", b"approved")
        other: Path = self._make_file("other.txt", b"opened")
        with self.assertRaises(PathNotAllowedError):
            self.tool._check_opened_source(source, other.stat())  # pylint: disable=protected-access

    @skipUnless(hasattr(os, "mkfifo"), "named pipes need os.mkfifo")
    def test_read_source_named_pipe_refused_without_blocking(self) -> None:
        """
        Tests that a named pipe swapped in for the source is refused as not_a_regular_file instead of
        blocking the open while it waits for a writer.
        """
        pipe: Path = self.tmp_root / "pipe"
        os.mkfifo(pipe)
        with self.assertRaises(ValueError) as context:
            self.tool._read_source(pipe)  # pylint: disable=protected-access
        self.assertTrue(str(context.exception).startswith("not_a_regular_file:"))

    # ------------------------------------------------------------------ _copy

    def test_copy_stages_private_source_privately(self) -> None:
        """
        Tests that the temp file holding a private source's bytes is readable only by its owner, even under
        umask 022, until the source's own mode is applied.
        """
        source: Path = self._make_file("secret.txt", b"secret")
        os.chmod(source, 0o600)
        modes: list[int] = []
        old_umask: int = os.umask(0o022)
        try:
            with patch.object(CopyFile, "_copy_metadata", side_effect=partial(self._record_temp_mode, modes)):
                self.tool._copy(source, self.tmp_root / "copy.txt", False)  # pylint: disable=protected-access
        finally:
            os.umask(old_umask)
        self.assertEqual(modes, [0o600])

    def test_copy_keeps_file_that_appeared_after_precheck(self) -> None:
        """
        Tests that without overwrite the copy never replaces a destination that appeared after the precheck.
        """
        source: Path = self._make_file("source.txt", b"copy")
        destination: Path = self._make_file("copy.txt", b"first writer")
        with self.assertRaises(ValueError) as context:
            self.tool._copy(source, destination, False)  # pylint: disable=protected-access
        self.assertTrue(str(context.exception).startswith("file_already_exists:"))
        self.assertEqual(destination.read_bytes(), b"first writer")
        self.assertEqual(sorted(os.listdir(self.tmp_root)), ["copy.txt", "source.txt"])
