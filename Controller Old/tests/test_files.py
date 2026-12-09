"""Verify release staging, file limits and preservation of the mounted source."""
import io
import os
import stat
import zipfile

import pytest

from hosting.files import copy_release, ensure_entrypoint, list_files, read_file, seed_release, stage_change, stage_zip
from hosting.uploads import ENTRYPOINTS, Problem


def zip_bytes(entries, *, compress=zipfile.ZIP_DEFLATED):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=compress) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return stream


def new_folder(root, name):
    folder = root / name
    folder.mkdir()
    return folder


@pytest.mark.parametrize("stack", ENTRYPOINTS)
def test_seed_populates_a_valid_starter(stack, tmp_path):
    release = new_folder(tmp_path, "release")
    seed_release(stack, release)
    ensure_entrypoint(release, stack)
    paths = [item["path"] for item in list_files(release)]
    assert paths == sorted(paths)
    for name in ENTRYPOINTS[stack]:
        assert name in paths and read_file(release, stack, name)
    assert stat.S_IMODE(release.stat().st_mode) == 0o755
    assert all(stat.S_IMODE((release / name).stat().st_mode) == 0o644 for name in paths)


def test_zip_accepts_nested_files_and_omits_finder_metadata(tmp_path):
    release = new_folder(tmp_path, "release")
    archive = zip_bytes([
        ("public/index.html", b"Small site"),
        ("public/Images/Header.png", b"\x00\xff\x01"),
        ("public/empty/", b""),
        ("public/.DS_Store", b"Finder settings"),
        ("__MACOSX/public/._index.html", b"Finder resource"),
    ])
    stage_zip(archive, release, "static")
    assert list_files(release) == [
        {"path": "public/Images/Header.png", "size": 3},
        {"path": "public/index.html", "size": 10},
    ]
    assert (release / "public" / "empty").is_dir()
    assert not (release / "__MACOSX").exists()
    assert read_file(release, "static", "public/Images/Header.png") == b"\x00\xff\x01"
    with pytest.raises(Problem) as failure:
        read_file(release, "static", "public/images/Header.png")
    assert failure.value.status == 400


class ForwardOnly(io.BytesIO):
    def seek(self, *args, **kwargs):
        raise io.UnsupportedOperation("forward-only body")


def test_zip_accepts_a_forward_only_body(tmp_path):
    release = new_folder(tmp_path, "release")
    source = ForwardOnly(zip_bytes([("app.py", b"application = object()")]).getvalue())
    stage_zip(source, release, "python")
    assert read_file(release, "python", "app.py") == b"application = object()"


@pytest.mark.parametrize(
    ("entries", "status"),
    [
        ([("readme.txt", b"Incomplete")], 400),
        ([("public/index.html", b"site"), ("public/index.php", b"")], 400),
        ([("public/index.html", b"site"), ("public/Index.html", b"duplicate name")], 400),
        ([("public/index.html", b"site"), ("public/asset.txt", b"\x00" * 17)], 413),
        ([("public/index.html", b"site"), ("public/assets/photo.png", b"\x00")], 413),
    ],
)
def test_rejected_archive_keeps_destination_empty(tmp_path, monkeypatch, entries, status):
    monkeypatch.setattr("hosting.uploads.MAX_FILE", 16)
    monkeypatch.setattr("hosting.uploads.MAX_ENTRIES", 3)
    release = new_folder(tmp_path, "release")
    with pytest.raises(Problem) as failure:
        stage_zip(zip_bytes(entries), release, "static")
    assert failure.value.status == status
    assert list(release.iterdir()) == []
    assert list(tmp_path.iterdir()) == [release]


def test_invalid_zip_keeps_destination_empty(tmp_path):
    release = new_folder(tmp_path, "release")
    with pytest.raises(Problem) as failure:
        stage_zip(io.BytesIO(b"not a zip"), release, "static")
    assert failure.value.status == 400
    assert list(release.iterdir()) == []


def test_revisions_are_independent_for_copy_edit_and_delete(tmp_path):
    original = new_folder(tmp_path, "original")
    stage_zip(zip_bytes([("public/index.html", b"old"), ("public/keep.txt", b"keep")]), original, "static")
    copied = new_folder(tmp_path, "copy")
    edited = new_folder(tmp_path, "edit")
    deleted = new_folder(tmp_path, "delete")
    stage_change(original, edited, "static", "public/index.html", b"new")
    stage_change(edited, deleted, "static", "public/index.html", None)
    copy_release(original, copied)

    assert read_file(original, "static", "public/index.html") == b"old"
    assert read_file(copied, "static", "public/index.html") == b"old"
    assert read_file(edited, "static", "public/index.html") == b"new"
    assert list_files(deleted) == [{"path": "public/keep.txt", "size": 4}]
    with pytest.raises(Problem) as failure:
        ensure_entrypoint(deleted, "static")
    assert failure.value.status == 400


def test_edit_can_create_nested_files_and_accept_empty_bytes(tmp_path):
    original = new_folder(tmp_path, "original")
    release = new_folder(tmp_path, "new")
    seed_release("static", original)
    stage_change(original, release, "static", "public/folder/subfolder/empty.txt", b"")
    assert read_file(release, "static", "public/folder/subfolder/empty.txt") == b""
    assert not (original / "public" / "folder").exists()
    ensure_entrypoint(release, "static")


def test_oversized_edit_preserves_original_and_does_not_publish(tmp_path, monkeypatch):
    original = new_folder(tmp_path, "original")
    release = new_folder(tmp_path, "new")
    (original / "app.py").write_bytes(b"old")
    monkeypatch.setattr("hosting.uploads.MAX_FILE", 3)
    with pytest.raises(Problem) as failure:
        stage_change(original, release, "python", "app.py", b"too long")
    assert failure.value.status == 413
    assert read_file(original, "python", "app.py") == b"old"
    assert list(release.iterdir()) == []


@pytest.mark.parametrize("link", ["symbolic", "hard"])
def test_staging_rejects_links_in_a_source_release(tmp_path, link):
    original = new_folder(tmp_path, "original")
    release = new_folder(tmp_path, "new")
    regular = tmp_path / "regular.txt"
    regular.write_bytes(b"outside the release")
    leaf = original / "linked.txt"
    if link == "symbolic":
        leaf.symlink_to(regular)
    else:
        os.link(regular, leaf)
    with pytest.raises(Problem) as failure:
        copy_release(original, release)
    assert failure.value.status == 400
    assert list(release.iterdir()) == []
    assert regular.read_bytes() == b"outside the release"


@pytest.mark.parametrize("relation", ["same", "inside", "ancestor"])
def test_copy_requires_independent_source_and_staging_folders(tmp_path, relation):
    outer = new_folder(tmp_path, "outer")
    inner = new_folder(outer, "inner")
    source, target = {"same": (outer, outer), "inside": (outer, inner), "ancestor": (inner, outer)}[relation]
    with pytest.raises(Problem) as failure:
        copy_release(source, target)
    assert failure.value.status == 409


def test_staging_cannot_replace_a_populated_destination(tmp_path):
    release = new_folder(tmp_path, "release")
    existing = release / "keep.txt"
    existing.write_bytes(b"existing contents")
    with pytest.raises(Problem) as failure:
        seed_release("static", release)
    assert failure.value.status == 409
    assert existing.read_bytes() == b"existing contents"
