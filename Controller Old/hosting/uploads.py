"""Validate project paths, size limits and ZIPs before files can be mounted."""

import re
import stat
import struct
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO


MAX_ARCHIVE = 16 * 1024 * 1024
MAX_EXPANDED = 32 * 1024 * 1024
MAX_FILE = 12 * 1024 * 1024
MAX_ENTRIES = 512
ENTRYPOINTS = {
    "static": ("public/index.html",),
    "php": ("public/index.php",),
    "python": ("app.py",),
    "dotnet": ("App.dll", "App.deps.json", "App.runtimeconfig.json"),
}
PUBLIC_ASSETS = {
    ".avif", ".css", ".csv", ".gif", ".htm", ".html", ".ico", ".jpeg", ".jpg",
    ".js", ".json", ".mjs", ".mp3", ".mp4", ".ogg", ".pdf", ".png", ".svg",
    ".txt", ".wasm", ".wav", ".webm", ".webp", ".woff", ".woff2", ".xml",
}
RESERVED_NAMES = {
    "dockerfile", "containerfile", "jenkinsfile", "compose.yml", "compose.yaml",
    "docker-compose.yml", "docker-compose.yaml", "azure-pipelines.yml",
    "bitbucket-pipelines.yml", "id_rsa", "id_ed25519", "kubeconfig",
    "node_modules", "__pycache__", "venv", "__macosx",
}


class Problem(Exception):
    """An error with a message safe to return through the API."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def require_stack(stack: str) -> None:
    if not isinstance(stack, str) or stack not in ENTRYPOINTS:
        raise Problem(400, "Choose static, php, python or dotnet.")


def project_path(raw: str, stack: str | None, *, directory: bool = False) -> Path:
    """Check the raw spelling first so Path cannot silently normalise a component."""
    if not isinstance(raw, str) or len(raw) > 220:
        raise Problem(400, "Use a relative path of up to 220 characters.")
    parts = raw.split("/")
    if len(parts) > 12 or any(
        not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. -]{0,79}", part)
        or part.endswith((" ", ".")) for part in parts
    ):
        raise Problem(400, "Use ordinary relative filenames without hidden files or folders.")
    for part in parts:
        name = part.lower()
        if (name in RESERVED_NAMES
                or name.startswith(("dockerfile.", "containerfile.", "docker-compose."))
                or (name.startswith("compose.") and name.endswith((".yaml", ".yml")))
                or name.endswith((".pem", ".key", ".p12", ".pfx", ".kdbx"))
                or re.search(r"(^|[._ -])(secrets?|credentials?|private[-_]?key)([._ -]|$)", name)
                or re.fullmatch(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", name)):
            raise Problem(400, "Choose an ordinary project name without credentials or deployment settings.")
    path = Path(*parts)
    if stack in ("static", "php") and parts[0].lower() == "public":
        if parts[0] != "public":
            raise Problem(400, "Use the exact folder name public.")
        if not directory:
            suffix = path.suffix.lower()
            if suffix not in PUBLIC_ASSETS and not (stack == "php" and suffix == ".php"):
                raise Problem(400, "The public folder accepts web assets and, for PHP sites, .php files.")
    return path


def member_path(info: zipfile.ZipInfo, stack: str) -> Path:
    raw = info.orig_filename
    return project_path(raw.removesuffix("/") if info.is_dir() else raw, stack, directory=info.is_dir())


def check_size(file_size: int, total: int) -> None:
    if file_size > MAX_FILE or total > MAX_EXPANDED:
        raise Problem(413, "Allow up to 12 MiB per file and 32 MiB per project.")


class ProjectIndex:
    """Track exact names and sizes, including the directories implied by a file path."""

    def __init__(self):
        self.entries: dict[str, tuple[Path, int | None]] = {}
        self.total = 0

    def add(self, path: Path, size: int | None) -> None:
        for parent in reversed(path.parents[:-1]):
            self._add(parent, None)
        self._add(path, size)

    def _add(self, path: Path, size: int | None) -> None:
        key = path.as_posix().casefold()
        previous = self.entries.get(key)
        if previous is not None:
            if previous == (path, None) and size is None:
                return
            raise Problem(400, "File and folder names must be unique and use consistent capitalisation.")
        if len(self.entries) >= MAX_ENTRIES:
            raise Problem(413, "A project can contain up to 512 files and folders.")
        if size is not None:
            check_size(size, self.total + size)
            self.total += size
        self.entries[key] = (path, size)

    def file_size(self, path: Path) -> int | None:
        entry = self.entries.get(path.as_posix().casefold())
        if entry is None:
            return None
        spelling, size = entry
        if spelling != path:
            raise Problem(400, "Use the exact capitalisation of the existing path.")
        if size is None:
            raise Problem(409, "Choose a regular file.")
        return size

    def check_entrypoint(self, stack: str) -> None:
        files = {path.as_posix() for path, size in self.entries.values() if size is not None}
        required = ENTRYPOINTS[stack]
        if not files.issuperset(required):
            raise Problem(400, "Required at the project root: " + ", ".join(required))


@contextmanager
def _seekable_archive(source: BinaryIO):
    try:
        source.seek(0)
    except (AttributeError, OSError):
        # HTTP request bodies can arrive as a forward-only stream.
        with tempfile.TemporaryFile() as saved:
            while block := source.read(min(65536, MAX_ARCHIVE + 1 - saved.tell())):
                saved.write(block)
                if saved.tell() > MAX_ARCHIVE:
                    raise Problem(413, "Upload a ZIP of up to 16 MiB.")
            saved.seek(0)
            yield saved
    else:
        yield source


def bounded_directory(source: BinaryIO) -> int:
    # Bound the central directory before ZipFile allocates its index.
    footer = struct.Struct("<4s4H2IH")
    source.seek(0, 2)
    size = source.tell()
    if size > MAX_ARCHIVE:
        raise Problem(413, "Upload a ZIP of up to 16 MiB.")
    tail_start = max(0, size - 65535 - footer.size - 20)
    source.seek(tail_start)
    tail = source.read(size - tail_start)
    marker = b"PK\x05\x06"
    if tail[-footer.size:][:4] == marker and tail.endswith(b"\0\0"):
        pos = len(tail) - footer.size
    else:
        pos = tail.rfind(marker, max(0, len(tail) - 65535 - footer.size))
    if pos < 0 or pos + footer.size > len(tail):
        raise Problem(400, "Upload a complete, valid ZIP file.")
    _, disk, first_disk, local_count, count, index_bytes, index_start, comment = footer.unpack_from(tail, pos)
    if (disk or first_disk or local_count != count or pos + footer.size + comment != len(tail)
            or index_start + index_bytes != tail_start + pos
            or (pos >= 20 and tail[pos - 20:pos - 16] == b"PK\x06\x07")):
        raise Problem(400, "Use a standard single-disk ZIP without a ZIP64 index.")
    if count > MAX_ENTRIES or index_bytes > 256 * 1024:
        raise Problem(413, "The ZIP allows up to 512 entries and a 256 KiB file index.")
    source.seek(0)
    return count


def _archive_index(archive: zipfile.ZipFile, stack: str, count: int):
    members = archive.infolist()
    if len(members) != count:
        raise Problem(400, "The ZIP index is inconsistent.")
    index = ProjectIndex()
    files = []
    explicit = set()
    expanded = 0
    for info in members:
        mode = stat.S_IFMT(info.external_attr >> 16)
        expected = stat.S_IFDIR if info.is_dir() else stat.S_IFREG
        if mode not in (0, expected) or info.flag_bits & 1 or (info.is_dir() and info.file_size):
            raise Problem(400, "The ZIP must contain only unencrypted regular files and folders.")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise Problem(400, "Use a standard stored or deflated ZIP.")
        expanded += info.file_size
        check_size(info.file_size, expanded)
        # Finder can add resource records and folder settings. Keep them outside the mount.
        raw = info.orig_filename
        if raw.startswith("__MACOSX/") or raw.split("/")[-1] == ".DS_Store":
            if any(p in ("", ".", "..") for p in raw.removesuffix("/").split("/")) or "\\" in raw or "\0" in raw:
                raise Problem(400, "Use ordinary relative filenames inside the ZIP.")
            continue
        path = member_path(info, stack)
        if path in explicit:
            raise Problem(400, "The ZIP contains duplicate entries.")
        explicit.add(path)
        index.add(path, None if info.is_dir() else info.file_size)
        if not info.is_dir():
            files.append((info, path))
    index.check_entrypoint(stack)
    return index, files


def unpack(source: BinaryIO, target: Path, stack: str) -> None:
    """The caller supplies a private empty target and discards it on failure."""
    require_stack(stack)
    if target.is_symlink() or not target.is_dir() or any(target.iterdir()):
        raise Problem(409, "Choose an empty staging folder.")
    try:
        with _seekable_archive(source) as stream:
            count = bounded_directory(stream)
            with zipfile.ZipFile(stream) as archive:
                index, files = _archive_index(archive, stack, count)
                for path, size in index.entries.values():
                    if size is None:
                        folder = target / path
                        folder.mkdir()
                        folder.chmod(0o755)
                for info, path in files:
                    out = target / path
                    remaining = info.file_size
                    with archive.open(info) as inp, out.open("xb") as dst:
                        while block := inp.read(min(65536, remaining + 1)):
                            remaining -= len(block)
                            if remaining < 0:
                                raise Problem(400, "A ZIP entry has an invalid length.")
                            dst.write(block)
                    if remaining:
                        raise Problem(400, "A ZIP entry is incomplete.")
                    out.chmod(0o644)
    except (zipfile.BadZipFile, EOFError, zlib.error, ValueError, NotImplementedError, struct.error) as exc:
        raise Problem(400, "Upload a complete, valid ZIP file.") from exc
    target.chmod(0o755)
