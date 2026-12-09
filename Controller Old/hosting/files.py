"""Build independent release directories for the container manager."""

import os
import stat
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO

from .uploads import Problem, ProjectIndex, project_path, require_stack, unpack


STARTERS = Path(__file__).resolve().parents[1] / "starters"
RELEASE_STAGING_PREFIX = ".release-"


def _directory(root: Path) -> None:
    try:
        mode = root.lstat().st_mode
    except FileNotFoundError as exc:
        raise Problem(404, "The release folder was not found.") from exc
    if not stat.S_ISDIR(mode):
        raise Problem(400, "Choose a regular folder without links.")


@contextmanager
def _staging(dest: Path, source: Path | None = None):
    _directory(dest)
    if source is not None:
        _directory(source)
        # samefile also recognises alternate casing on case-insensitive Mac volumes.
        if (source.samefile(dest) or any(source.samefile(p) for p in dest.resolve().parents)
                or any(dest.samefile(p) for p in source.resolve().parents)):
            raise Problem(409, "Source and staging folders must be separate.")
    if any(dest.iterdir()):
        raise Problem(409, "Choose an empty staging folder.")
    with tempfile.TemporaryDirectory(prefix=RELEASE_STAGING_PREFIX, dir=dest.parent) as folder:
        staged = Path(folder)
        yield staged
        staged.chmod(0o755)
        # A failed copy or edit leaves the original release and destination intact.
        os.replace(staged, dest)


def _raise_walk_error(error: OSError) -> None:
    raise Problem(409, "A release folder could not be read.") from error


def _index(root: Path, stack: str | None = None) -> ProjectIndex:
    _directory(root)
    index = ProjectIndex()
    for folder, dirs, files, fd in os.fwalk(root, onerror=_raise_walk_error, follow_symlinks=False):
        for name in dirs + files:
            meta = os.stat(name, dir_fd=fd, follow_symlinks=False)
            directory = stat.S_ISDIR(meta.st_mode)
            if not directory and (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1):
                raise Problem(400, "The release accepts only regular files and directories without links.")
            relative = (Path(folder) / name).relative_to(root).as_posix()
            path = project_path(relative, stack, directory=directory)
            index.add(path, None if directory else meta.st_size)
    return index


def _read(root: Path, relative: Path, size: int) -> bytes:
    # Resolve every component through an open directory, without following links.
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        with ExitStack() as handles:
            fd = os.open(root, directory_flags)
            handles.callback(os.close, fd)
            for name in relative.parts[:-1]:
                fd = os.open(name, directory_flags, dir_fd=fd)
                handles.callback(os.close, fd)
            leaf = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(leaf, "rb") as stream:
                meta = os.fstat(leaf)
                if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size != size:
                    raise Problem(409, "The release file changed during the operation.")
                data = stream.read(size + 1)
    except OSError as exc:
        raise Problem(409, "The release file could not be read.") from exc
    if len(data) != size:
        raise Problem(409, "The release file changed during the operation.")
    return data


def _populate(source: Path, dest: Path, index: ProjectIndex,
              replacement_path: Path | None = None, replacement: bytes | None = None) -> None:
    for path, size in index.entries.values():
        out = dest / path
        if size is None:
            out.mkdir()
            out.chmod(0o755)
        else:
            data = replacement if path == replacement_path else _read(source, path, size)
            with out.open("xb") as stream:
                stream.write(data)
            out.chmod(0o644)


def seed_release(stack: str, dest: Path) -> None:
    """Populate the empty destination with the approved starter for this stack."""
    require_stack(stack)
    source = STARTERS / stack
    with _staging(dest, source) as staged:
        index = _index(source, stack)
        index.check_entrypoint(stack)
        _populate(source, staged, index)


def stage_zip(source: BinaryIO, dest: Path, stack: str) -> None:
    """Stage a complete ZIP, including the required stack entrypoint."""
    with _staging(dest) as staged:
        unpack(source, staged, stack)


def copy_release(src: Path, dest: Path) -> None:
    """Copy safe directories and file contents to a new mount folder."""
    with _staging(dest, src) as staged:
        _populate(src, staged, _index(src))


def stage_change(src: Path, dest: Path, stack: str, relative_path: str, data: bytes | None) -> None:
    """Stage one byte-for-byte write or file deletion; stopped projects may lack an entrypoint."""
    require_stack(stack)
    path = project_path(relative_path, stack)
    if data is not None and not isinstance(data, bytes):
        raise Problem(400, "Supply bytes for the new file contents.")
    with _staging(dest, src) as staged:
        index = _index(src, stack)
        old_size = index.file_size(path)
        if old_size is not None:
            del index.entries[path.as_posix().casefold()]
            index.total -= old_size
        elif data is None:
            raise Problem(404, "The file was not found.")
        if data is not None:
            index.add(path, len(data))
        _populate(src, staged, index, path, data)


def ensure_entrypoint(root: Path, stack: str) -> None:
    """Validate the current release before it is mounted to run."""
    require_stack(stack)
    _index(root, stack).check_entrypoint(stack)


def list_files(root: Path) -> list[dict]:
    """Return regular files in path order, with sizes in bytes."""
    entries = _index(root).entries.values()
    return [{"path": path.as_posix(), "size": size}
            for path, size in sorted(entries) if size is not None]


def read_file(root: Path, stack: str, relative_path: str) -> bytes:
    """Read a project file as bytes using its exact, case-preserved name."""
    require_stack(stack)
    path = project_path(relative_path, stack)
    size = _index(root, stack).file_size(path)
    if size is None:
        raise Problem(404, "The file was not found.")
    return _read(root, path, size)
