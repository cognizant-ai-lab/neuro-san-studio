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
from collections.abc import Callable
from logging import Logger
from logging import getLogger
from pathlib import Path
from uuid import uuid4

from neuro_san_studio.coded_tools.file_management.path_not_allowed_error import PathNotAllowedError


# pylint: disable=too-few-public-methods
class AtomicFileWriter:
    """
    Writes a file the safe way for the file management tools (write_file, copy_file).

    The content goes to a temp file in the target's own directory, and the temp file is then installed at
    the target in one atomic step. A failed write never leaves a partial file at the target, and a reader
    never sees a half-written one. Keeping the temp file in the same directory means the install never
    crosses a filesystem boundary.

    Without overwrite the install uses os.link(), which fails when the target exists, so a file that
    appears after the caller's checks is never replaced. With overwrite it uses os.replace().
    """

    @staticmethod
    def write(
        file_path: Path,
        content: bytes,
        overwrite: bool,
        set_metadata: Callable[[Path], None],
        create_mode: int = 0o666,
    ) -> bool:
        """
        Write content to file_path through a temp file and an atomic install.

        The temp file starts with create_mode filtered by the umask. The default 0o666 matches a plain
        open(). A caller writing private content passes 0o600, so the content is never readable by others
        before set_metadata sets the final mode.

        :param file_path: The resolved path to write. Its parent directory must exist.
        :param content: The bytes to write.
        :param overwrite: True to replace an existing file, False to fail when one exists.
        :param set_metadata: Called with the temp file's path after the content is written and before the
                install, so the caller can set the new file's mode and times.
        :param create_mode: The permission bits the temp file is created with, before the umask applies.
        :return: True when file_path did not exist before the write.
        :raises ValueError: path_not_allowed when the parent directory no longer resolves to itself,
                file_already_exists when the target exists and overwrite is False, or write_error on a
                permission or I/O failure.
        """
        AtomicFileWriter._check_parent_unchanged(file_path)
        created: bool = not AtomicFileWriter._target_exists(file_path)

        tmp_path: Path | None = None
        try:
            # The temp name does not include the target's name, so a long target name cannot push it past the
            # filesystem's name length limit. O_EXCL refuses a temp name that already exists, so the content
            # can only land in a new file. O_BINARY exists only on Windows; without it Windows writes each
            # "\n" as "\r\n".
            tmp_path = file_path.parent / f".{uuid4().hex}.tmp"
            flags: int = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
            fd: int = os.open(tmp_path, flags, create_mode)
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            set_metadata(tmp_path)
            AtomicFileWriter._install_temp_file(tmp_path, file_path, overwrite)
            tmp_path = None  # the target path now owns the file
        except PermissionError as exc:
            raise ValueError(f"write_error: Permission denied writing '{file_path}'.") from exc
        except OSError as exc:
            raise ValueError(f"write_error: Could not write '{file_path}': {exc}") from exc
        finally:
            # A failed write must not leave the temp file behind.
            if tmp_path is not None:
                AtomicFileWriter._remove_temp_file(tmp_path)

        return created

    @staticmethod
    def _check_parent_unchanged(file_path: Path) -> None:
        """
        Refuse the write when the parent directory no longer resolves to itself.

        The caller's access check ran on the resolved path, but the calls that follow walk the path string
        again. Resolving the parent right before the write catches a directory that was replaced since the
        check, for example by a symlink that points somewhere else. This narrows the window between the check
        and the write to the few system calls in between.

        :param file_path: The resolved path to write.
        :raises PathNotAllowedError: path_not_allowed when the parent resolves elsewhere.
        :raises ValueError: write_error when the parent cannot be resolved.
        """
        parent: Path = file_path.parent
        try:
            actual_parent: Path = parent.resolve(strict=True)
        except OSError as exc:
            raise ValueError(f"write_error: Could not resolve parent of '{file_path}': {exc}") from exc
        if actual_parent != parent:
            raise PathNotAllowedError(
                f"path_not_allowed: parent of '{file_path}' no longer resolves to the authorized "
                f"directory (now '{actual_parent}'); refusing to write."
            )

    @staticmethod
    def _target_exists(file_path: Path) -> bool:
        """
        Report whether a file already exists at the target path.

        The answer feeds the 'created' result only. The install step, not this check, is what keeps a
        file that appears later from being replaced.

        :param file_path: The resolved path to write.
        :return: True when something exists at file_path.
        :raises ValueError: write_error when the path cannot be checked.
        """
        try:
            file_path.stat()
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ValueError(f"write_error: Could not stat '{file_path}': {exc}") from exc
        return True

    @staticmethod
    def _install_temp_file(tmp_path: Path, file_path: Path, overwrite: bool) -> None:
        """
        Install the written temp file at the target path in one atomic step.

        On a filesystem without hard links, os.link() raises an OSError other than FileExistsError. That
        fails closed as write_error, because falling back to an existence check plus os.replace() could
        replace a file that appears in between.

        :param tmp_path: The written temp file.
        :param file_path: The target path.
        :param overwrite: True to replace an existing target with os.replace(), False to create it with
                os.link().
        :raises ValueError: file_already_exists when overwrite is False and the target exists, or
                write_error when hard links are not available.
        :raises PermissionError: when the install is not permitted; the caller turns it into write_error.
        """
        if overwrite:
            os.replace(tmp_path, file_path)
            return
        try:
            os.link(tmp_path, file_path)
        except FileExistsError as exc:
            raise ValueError(f"file_already_exists: '{file_path}' already exists and 'overwrite' is False.") from exc
        except PermissionError:
            # Not a hard-link support problem; the caller reports it as permission denied.
            raise
        except OSError as exc:
            raise ValueError(
                f"write_error: Cannot guarantee no-clobber creation of '{file_path}' on this filesystem "
                f"(hard links unavailable: {exc}). Retry with 'overwrite' set to True if replacing is acceptable."
            ) from exc
        # The target is installed, so failing to remove the extra temp link must not fail the write.
        AtomicFileWriter._remove_temp_file(tmp_path)

    @staticmethod
    def _remove_temp_file(tmp_path: Path) -> None:
        """
        Remove a temp file, logging instead of raising when that fails.

        :param tmp_path: The temp file to remove.
        """
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            # Nothing to clean up, for example when os.open() itself failed.
            return
        except OSError as exc:
            logger: Logger = getLogger(AtomicFileWriter.__name__)
            logger.warning("AtomicFileWriter: could not remove temp file %s: %s", tmp_path, exc)
