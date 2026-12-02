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
import errno
import os
import stat as stat_module
from datetime import datetime
from datetime import timezone
from functools import partial
from logging import Logger
from logging import getLogger
from pathlib import Path
from typing import Any

from neuro_san.interfaces.coded_tool import CodedTool

from neuro_san_studio.coded_tools.file_management.atomic_file_writer import AtomicFileWriter
from neuro_san_studio.coded_tools.file_management.path_access import PathAccess
from neuro_san_studio.coded_tools.file_management.path_not_allowed_error import PathNotAllowedError
from neuro_san_studio.coded_tools.file_management.read_file import MAX_FILE_BYTES
from neuro_san_studio.coded_tools.file_management.sly_data_history import SlyDataHistory

COPY_FILE_HISTORY_KEY: str = "copy_file_history"  # sly_data key for the list of copy destinations

# Flags for opening the source: never follow a symlink at the file itself, never block on a pipe that was
# swapped in, keep the bytes exact on Windows, and keep the descriptor out of child processes. A flag the
# platform lacks counts as 0; the checks after the open still apply there.
_OPEN_SOURCE_FLAGS: int = (
    os.O_RDONLY
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
    | getattr(os, "O_BINARY", 0)
    | getattr(os, "O_CLOEXEC", 0)
)

# The temp file is created private, because the source may be private and its own mode is set only after
# the content is written.
_PRIVATE_CREATE_MODE: int = 0o600


class CopyFile(CodedTool):
    """
    CodedTool that copies one local file to a new path, like cp, and leaves the source unchanged.

    The source and the destination must both pass the operator's allow and block lists (see PathAccess).
    The source must be a regular file of at most MAX_FILE_BYTES, the same cap as read_file. The destination
    is written the way write_file writes, through a temp file and an atomic install (see AtomicFileWriter),
    and replacing an existing file needs overwrite=True.

    The copy keeps the source's permission bits and its access and modification times, like cp -p. It
    drops set-user-ID and set-group-ID, and it does not copy file flags or extended attributes, since an
    immutable flag on the temp file would block its install. The copy is owned by the user the server
    runs as.

    Errors are raised as ValueError with one of these message prefixes:
        invalid_input          – a path, the overwrite flag or an operator list is missing or invalid.
        path_not_allowed       – a path fails the allow or block lists, or the source or the destination's
                                 directory changed between the check and the copy.
        path_not_found         – the source does not exist.
        is_a_directory         – the source or the destination is a directory.
        not_a_regular_file     – the source is a pipe, socket or device.
        file_too_large         – the source is larger than MAX_FILE_BYTES.
        same_file              – the source and the destination are the same file.
        parent_not_found       – the destination's parent directory does not exist.
        parent_not_a_directory – the destination's parent exists but is not a directory.
        file_already_exists    – the destination exists and overwrite is False.
        read_error             – the source could not be read.
        write_error            – the destination could not be written.
    """

    async def async_invoke(self, args: dict[str, Any], sly_data: dict[str, Any] | None) -> dict[str, Any]:
        """
        Copy the source file to the destination path and record the copy in sly_data.

        :param args: The tool arguments. The LLM sets "source_path", "destination_path" and the optional
                "overwrite" flag (default False). The operator sets "allowed_paths" (required) and the
                optional "allowed_file_extensions", "blocked_paths" and "blocked_file_extensions", exactly as
                for write_file; both paths are checked against them.
        :param sly_data: Private session data. On success the resolved destination is added to the
                "copy_file_history" list, deduped and in insertion order. May be None, which records nothing.
        :return: A dictionary with "source_path" and "destination_path" (both resolved), "bytes_copied",
                "overwritten" (True when an existing file was replaced) and "copied_at" (ISO-8601 UTC).
        :raises ValueError: With one of the message prefixes listed in the class docstring.
        """
        source, destination, overwrite = await self._async_precheck(args)
        bytes_copied, overwritten = await self._async_copy(source, destination, overwrite)
        await SlyDataHistory.async_record(sly_data, "copy_file_history_lock", COPY_FILE_HISTORY_KEY, destination)

        return {
            "source_path": str(source),
            "destination_path": str(destination),
            "bytes_copied": bytes_copied,
            "overwritten": overwritten,
            "copied_at": datetime.now(timezone.utc).isoformat(),
        }

    async def _async_precheck(self, args: dict[str, Any]) -> tuple[Path, Path, bool]:
        """
        Run every check that comes before the copy.

        Both access checks run before any existence check, so a path outside the allowed lists gets
        path_not_allowed rather than path_not_found or file_already_exists.

        :param args: The tool arguments.
        :return: The resolved source, the resolved destination and the overwrite flag.
        :raises ValueError: invalid_input, path_not_allowed, or an error from the source or destination checks.
        """
        source: Path = await PathAccess.async_resolve_path(args, "source_path")
        destination: Path = await PathAccess.async_resolve_path(args, "destination_path")
        await PathAccess.async_validate_and_check_access(args, source)
        await PathAccess.async_validate_and_check_access(args, destination)
        overwrite: bool = PathAccess.validate_bool(args, "overwrite", False)
        source_status: os.stat_result = await asyncio.to_thread(self._check_source, source)
        await asyncio.to_thread(self._check_destination, source, source_status, destination, overwrite)
        return source, destination, overwrite

    async def _async_copy(self, source: Path, destination: Path, overwrite: bool) -> tuple[int, bool]:
        """
        Copy the file in a worker thread, so the event loop is not blocked, and log the outcome.

        :param source: The resolved source path.
        :param destination: The resolved destination path.
        :param overwrite: True when an existing destination may be replaced.
        :return: The number of bytes copied, and True when an existing file was replaced.
        :raises ValueError: An error that _copy raises.
        """
        logger: Logger = getLogger(self.__class__.__name__)
        logger.info("CopyFile: copying %s to %s", source, destination)
        bytes_copied, overwritten = await asyncio.to_thread(self._copy, source, destination, overwrite)
        logger.info(
            "CopyFile: copied %d bytes from %s to %s (overwritten=%s)", bytes_copied, source, destination, overwritten
        )
        return bytes_copied, overwritten

    def _check_source(self, source: Path) -> os.stat_result:
        """
        Check that the source is a regular file within the size cap.

        :param source: The resolved source path.
        :return: The source's stat result.
        :raises ValueError: path_not_found, is_a_directory, not_a_regular_file, file_too_large or read_error.
        """
        try:
            source_status: os.stat_result = source.stat()
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise ValueError(f"path_not_found: Source '{source}' does not exist. Check 'source_path'.") from exc
        except OSError as exc:
            raise ValueError(f"read_error: Could not stat source '{source}': {exc}") from exc

        if stat_module.S_ISDIR(source_status.st_mode):
            raise ValueError(
                f"is_a_directory: Source '{source}' is a directory. copy_file copies a single file, so set "
                "'source_path' to a file."
            )
        if not stat_module.S_ISREG(source_status.st_mode):
            raise ValueError(
                f"not_a_regular_file: Source '{source}' is not a regular file (for example a pipe, socket or "
                "device), so it cannot be copied. Choose a regular file as 'source_path'."
            )
        if source_status.st_size > MAX_FILE_BYTES:
            raise ValueError(
                f"file_too_large: Source '{source}' is {source_status.st_size} bytes; exceeds the "
                f"{MAX_FILE_BYTES}-byte limit."
            )
        return source_status

    def _check_destination(
        self, source: Path, source_status: os.stat_result, destination: Path, overwrite: bool
    ) -> None:
        """
        Check that the destination can take the copy.

        :param source: The resolved source path, used to suggest a file path inside a directory.
        :param source_status: The source's stat result, used to spot a copy onto itself.
        :param destination: The resolved destination path.
        :param overwrite: True when an existing file may be replaced.
        :raises ValueError: is_a_directory, same_file, file_already_exists, parent_not_found,
                parent_not_a_directory or write_error.
        """
        destination_status: os.stat_result | None = None
        try:
            destination_status = destination.stat()
        except (FileNotFoundError, NotADirectoryError):
            # Nothing exists there yet; the parent check below says why when the path cannot be created.
            pass
        except OSError as exc:
            raise ValueError(f"write_error: Could not stat destination '{destination}': {exc}") from exc

        if destination_status is None:
            self._check_parent(destination)
            return
        if stat_module.S_ISDIR(destination_status.st_mode):
            raise ValueError(
                f"is_a_directory: Destination '{destination}' is a directory. To copy into it, set "
                f"'destination_path' to '{destination / source.name}'."
            )
        # Compare device and inode numbers, as cp does, so two different paths to one file are refused too.
        if os.path.samestat(source_status, destination_status):
            raise ValueError(
                f"same_file: '{source}' and '{destination}' are the same file, so there is nothing to copy. "
                "Choose another 'destination_path'."
            )
        if not overwrite:
            raise ValueError(
                f"file_already_exists: '{destination}' already exists. Set 'overwrite' to true to replace it, "
                "or choose another 'destination_path'."
            )

    def _check_parent(self, destination: Path) -> None:
        """
        Check that the destination's parent is an existing directory.

        :param destination: The resolved destination path, which does not exist yet.
        :raises ValueError: parent_not_a_directory or parent_not_found.
        """
        parent: Path = destination.parent
        if parent.is_dir():
            return
        if parent.exists():
            raise ValueError(
                f"parent_not_a_directory: Parent '{parent}' of '{destination}' exists but is not a directory. "
                "Choose a 'destination_path' inside a directory."
            )
        raise ValueError(
            f"parent_not_found: Parent directory '{parent}' of '{destination}' does not exist. Create it "
            "first, or choose a 'destination_path' in an existing directory."
        )

    def _copy(self, source: Path, destination: Path, overwrite: bool) -> tuple[int, bool]:
        """
        Copy the source's bytes and metadata to the destination.

        :param source: The resolved source path.
        :param destination: The resolved destination path.
        :param overwrite: True when an existing destination may be replaced.
        :return: The number of bytes copied, and True when an existing file was replaced.
        :raises ValueError: An error that _read_source or AtomicFileWriter.write raises.
        """
        content, source_status = self._read_source(source)
        created: bool = AtomicFileWriter.write(
            destination, content, overwrite, partial(self._copy_metadata, source_status), _PRIVATE_CREATE_MODE
        )
        return len(content), not created

    def _read_source(self, source: Path) -> tuple[bytes, os.stat_result]:
        """
        Open the source, check that it is still the file the access check approved, and read it.

        At most MAX_FILE_BYTES + 1 bytes are read, so a file that grew after the size check is refused
        instead of being loaded whole.

        :param source: The resolved source path.
        :return: The source's content and the opened file's stat result.
        :raises PathNotAllowedError: path_not_allowed when the source changed after the access check.
        :raises ValueError: not_a_regular_file, file_too_large or read_error.
        """
        try:
            fd: int = os.open(source, _OPEN_SOURCE_FLAGS)
        except PermissionError as exc:
            raise ValueError(f"read_error: Permission denied reading '{source}'.") from exc
        except OSError as exc:
            # With O_NOFOLLOW, open() fails with ELOOP when the file itself was swapped for a symlink.
            if exc.errno == errno.ELOOP:
                raise self._source_changed_error(source) from exc
            raise ValueError(f"read_error: Could not read '{source}': {exc}") from exc

        try:
            with os.fdopen(fd, "rb") as handle:
                # Reading can update the access time (relatime), so take the metadata first, as cp -p does.
                source_status: os.stat_result = os.fstat(handle.fileno())
                self._check_opened_source(source, source_status)
                content: bytes = handle.read(MAX_FILE_BYTES + 1)
        except PermissionError as exc:
            raise ValueError(f"read_error: Permission denied reading '{source}'.") from exc
        except OSError as exc:
            raise ValueError(f"read_error: Could not read '{source}': {exc}") from exc

        if len(content) > MAX_FILE_BYTES:
            raise ValueError(f"file_too_large: Source '{source}' exceeds the {MAX_FILE_BYTES}-byte limit.")
        return content, source_status

    def _check_opened_source(self, source: Path, opened_status: os.stat_result) -> None:
        """
        Refuse an opened source that is not a regular file, or that the source path no longer leads to.

        The access check approved the source path, but the open walked that path again. Resolving it after
        the open catches a directory on the way that was swapped for a symlink. Comparing device and inode
        numbers catches a path that now names a different file than the one opened. This narrows the window
        between the check and the read to the few system calls in between.

        :param source: The resolved source path.
        :param opened_status: The stat result of the opened file.
        :raises PathNotAllowedError: path_not_allowed when the path no longer leads to the opened file.
        :raises ValueError: not_a_regular_file when the opened file is not a regular file, or read_error when
                the path cannot be checked again.
        """
        if not stat_module.S_ISREG(opened_status.st_mode):
            raise ValueError(
                f"not_a_regular_file: Source '{source}' is not a regular file (for example a pipe, socket or "
                "device), so it cannot be copied. Choose a regular file as 'source_path'."
            )
        try:
            current_path: Path = source.resolve(strict=True)
            current_status: os.stat_result = source.lstat()
        except OSError as exc:
            raise ValueError(f"read_error: Could not check source '{source}' again: {exc}") from exc
        if current_path != source or not os.path.samestat(current_status, opened_status):
            raise self._source_changed_error(source)

    @staticmethod
    def _source_changed_error(source: Path) -> PathNotAllowedError:
        """
        Build the error for a source that changed between the access check and the read.

        :param source: The resolved source path.
        :return: The path_not_allowed error to raise.
        """
        return PathNotAllowedError(
            f"path_not_allowed: Source '{source}' changed after the access check; refusing to copy it."
        )

    @staticmethod
    def _copy_metadata(source_status: os.stat_result, tmp_path: Path) -> None:
        """
        Give the temp file the source's permission bits and its access and modification times.

        :param source_status: The source's stat result.
        :param tmp_path: The temp file that will be installed as the copy.
        """
        # The copy belongs to the server's user, so keeping set-user-ID or set-group-ID would let anyone run
        # it as that user. cp drops them too when it cannot keep the owner.
        mode: int = stat_module.S_IMODE(source_status.st_mode) & ~(stat_module.S_ISUID | stat_module.S_ISGID)
        os.chmod(tmp_path, mode)
        os.utime(tmp_path, ns=(source_status.st_atime_ns, source_status.st_mtime_ns))
