"""Exercise the HTTP contract and recovery without access to any Docker host."""
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import zipfile

import pytest

from hosting.api import create_app
from hosting.config import Config

TOKEN = b"local-test-only"
AUTH = {"Authorization": "Bearer " + TOKEN.decode()}
USER = "/api/users/tif23000460"
ITEM = USER + "/containers/coursework"


class MemoryRuntime:
    def __init__(self):
        self.states = {}
        self.fail_start = False
        self.fail_remove = False
        self.starts = 0
        self.restarts = 0

    def write_compose(self, directory, record, source):
        (directory / "docker-compose.yaml").write_text("source: " + str(source))

    def start(self, directory, record, *, restart=False):
        self.starts += 1
        self.restarts += restart
        if self.fail_start:
            self.fail_start = False
            raise RuntimeError("test startup failed")
        self.states[record["key"]] = "running"

    def stop(self, directory, record):
        self.states[record["key"]] = "stopped"

    def remove(self, directory, record):
        if self.fail_remove:
            self.fail_remove = False
            raise RuntimeError("test deletion interrupted")
        self.states.pop(record["key"], None)

    def status(self, record):
        return self.states.get(record["key"], "missing")


@pytest.fixture
def setup(tmp_path):
    cfg = Config(tmp_path / "control", tmp_path / "user-folders", "localhost", 5060, 8090, 3)
    cfg.initialise()
    runtime = MemoryRuntime()
    app = create_app(cfg, runtime, TOKEN)
    return cfg, runtime, app


def ready(app):
    c = app.test_client()
    assert c.post("/api/users", headers=AUTH, json={"user_id": "TIF23000460"}).status_code == 201
    made = c.post(USER + "/containers", headers=AUTH, json={"container_id": "coursework", "stack": "static"})
    assert made.status_code == 201, made.json
    return c, made.json


def test_only_authenticated_operator_can_provision(setup):
    cfg, _, app = setup
    c = app.test_client()
    assert c.get("/health").json == {"status": "ok"}
    assert c.get("/", headers=AUTH).status_code == 404
    assert c.get("/static/app.js", headers=AUTH).status_code == 404
    assert c.put(USER).status_code == 401
    assert c.post("/api/users", headers=AUTH, json={"user_id": "../outside"}).status_code == 400
    assert c.post("/api/users", headers=AUTH, json={"user_id": 5}).status_code == 400
    assert c.get(USER + "/containers", headers=AUTH).status_code == 404
    assert c.put(USER, headers=AUTH).status_code == 201
    assert c.put(USER, headers=AUTH).status_code == 200
    existing = cfg.users / "unrelated"
    existing.mkdir()
    (existing / "keep").write_text("owned by a different application")
    assert c.put("/api/users/unrelated", headers=AUTH).status_code == 409
    assert (existing / "keep").exists()
    (cfg.users / "shortcut").symlink_to(existing, target_is_directory=True)
    assert c.put("/api/users/shortcut", headers=AUTH).status_code == 409


def test_same_container_id_in_two_users_is_independent(setup):
    cfg, _, app = setup
    c, first = ready(app)
    assert first["desired"] == first["status"] == "running"
    assert first["directory"] == "tif23000460/coursework"
    assert (cfg.users / first["compose_file"]).is_file()
    assert (cfg.users / first["mounted_folder"] / "public/index.html").is_file()
    second_user = "/api/users/other"
    assert c.put(second_user, headers=AUTH).status_code == 201
    other = second_user + "/containers/coursework"
    assert c.get(other + "/files", headers=AUTH).status_code == 404
    second = c.post(second_user + "/containers", headers=AUTH, json={"container_id": "coursework"}).json
    assert second["url"] != first["url"]
    assert c.post(USER + "/containers", headers=AUTH, json={"container_id": "COURSEWORK"}).status_code == 409
    assert c.delete(ITEM, headers=AUTH).status_code == 204
    assert not (cfg.users / first["directory"]).exists()
    assert c.get(ITEM, headers=AUTH).status_code == 404
    assert c.get(other, headers=AUTH).json["status"] == "running"
    assert c.get(USER + "/containers", headers=AUTH).json == {"containers": []}


def test_lifecycle_config_and_named_mounts(setup):
    cfg, _, app = setup
    c, first = ready(app)
    assert c.post(ITEM + "/stop", headers=AUTH).json["status"] == "stopped"
    opts = {"subdomain": "week-2", "cpus": 0.75, "memory_mb": 192, "mount_folder": "staging"}
    updated = c.patch(ITEM + "/compose", headers=AUTH, json=opts)
    assert updated.status_code == 200, updated.json
    data = updated.json
    assert data["desired"] == data["status"] == "stopped"
    assert data["settings"] == opts and data["url"].startswith("http://week-2-")
    assert data["mounted_folder"] != first["mounted_folder"]
    assert str(cfg.users / data["mounted_folder"]).encode() in c.get(ITEM + "/compose", headers=AUTH).data
    file = ITEM + "/files/public/only-here.txt"
    assert c.put(file, headers=AUTH, data=b"staging").status_code == 200
    assert c.patch(ITEM + "/compose", headers=AUTH, json={"mount_folder": "site"}).status_code == 200
    assert c.get(file, headers=AUTH).status_code == 404
    assert c.patch(ITEM + "/compose", headers=AUTH, json={"mount_folder": "staging"}).status_code == 200
    assert c.get(file, headers=AUTH).data == b"staging"
    assert c.post(ITEM + "/restart", headers=AUTH).json["status"] == "running"
    assert c.post(ITEM + "/start", headers=AUTH).json["status"] == "running"


@pytest.mark.parametrize("bad", [
    {"cpus": True}, {"cpus": 0}, {"cpus": 100}, {"memory_mb": 2}, {"memory_mb": 192.5},
    {"mount_folder": "/tmp"}, {"mount_folder": "a/b"}, {"subdomain": "other.example"},
    {"image": "arbitrary"}, {"volumes": ["/:/srv"]}, {"labels": ["raw"]}, {},
])
def test_configuration_rejects_unmanaged_values(setup, bad):
    _, _, app = setup
    c, first = ready(app)
    assert c.patch(ITEM + "/compose", headers=AUTH, json=bad).status_code == 400
    assert c.get(ITEM, headers=AUTH).json["settings"] == first["settings"]


def test_file_bytes_replace_delete_revisions_and_zip(setup):
    _, _, app = setup
    c, _ = ready(app)
    file = ITEM + "/files/public/images/cover.png"
    first_tag = c.get(ITEM + "/files", headers=AUTH).headers["ETag"]
    first = c.put(file, headers={**AUTH, "If-Match": first_tag}, data=b"\x00\xffimage")
    assert first.status_code == 200 and first.headers["ETag"] != first_tag
    assert c.put(file, headers={**AUTH, "If-Match": first_tag}, data=b"stale").status_code == 412
    response = c.get(file, headers=AUTH)
    assert response.data == b"\x00\xffimage" and response.mimetype == "application/octet-stream"
    assert c.get(file, headers=AUTH).headers["Content-Disposition"] == "attachment"
    assert c.put(file, headers=AUTH, data=b"edited").status_code == 200
    assert c.get(file, headers=AUTH).data == b"edited"
    assert c.delete(file, headers=AUTH).status_code == 200
    assert c.get(file, headers=AUTH).status_code == 404
    assert c.delete(ITEM + "/files/public/index.html", headers=AUTH).status_code == 400
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("public/index.html", "A complete new site")
    assert c.put(ITEM + "/archive", headers=AUTH, data=buf.getvalue(), content_type="application/zip").status_code == 200
    assert c.get(ITEM + "/files/public/index.html", headers=AUTH).data == b"A complete new site"
    assert c.put(ITEM + "/archive", headers=AUTH, data=b"unusable", content_type="application/zip").status_code == 400
    assert c.get(ITEM + "/files/public/index.html", headers=AUTH).data == b"A complete new site"


def test_partial_deployment_can_be_assembled_while_stopped(setup):
    _, _, app = setup
    c, _ = ready(app)
    file = ITEM + "/files/public/index.html"
    assert c.post(ITEM + "/stop", headers=AUTH).status_code == 200
    assert c.delete(file, headers=AUTH).status_code == 200
    assert c.post(ITEM + "/start", headers=AUTH).status_code == 400
    assert c.get(ITEM, headers=AUTH).json["status"] == "stopped"
    assert c.put(file, headers=AUTH, data=b"ready").status_code == 200
    assert c.post(ITEM + "/start", headers=AUTH).json["status"] == "running"


def test_failed_reconfiguration_restores_last_release_and_compose(setup):
    _, runtime, app = setup
    c, original = ready(app)
    first_yaml = c.get(ITEM + "/compose", headers=AUTH).data
    runtime.fail_start = True
    assert c.patch(ITEM + "/compose", headers=AUTH, json={"mount_folder": "preview"}).status_code == 503
    assert c.get(ITEM, headers=AUTH).json == original
    assert c.get(ITEM + "/compose", headers=AUTH).data == first_yaml
    runtime.fail_remove = True
    assert c.delete(ITEM, headers=AUTH).status_code == 503
    assert c.get(ITEM, headers=AUTH).status_code == 404
    assert not runtime.states


def test_recovery_of_interrupted_update_and_concurrent_provision(setup):
    cfg, _, app = setup
    c, first = ready(app)
    path = cfg.users / first["directory"] / "record.json"
    record = json.loads(path.read_text())
    record["pending"] = "restore"
    path.write_text(json.dumps(record))
    (path.parent / "docker-compose.yaml").write_text("incomplete")
    assert c.get(ITEM, headers=AUTH).json == first
    assert "pending" not in json.loads(path.read_text())
    assert c.get(ITEM + "/compose", headers=AUTH).data != b"incomplete"
    def provision(_):
        return app.test_client().put("/api/users/simultaneous", headers=AUTH).status_code
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(provision, range(4))) == [200, 200, 200, 201]


@pytest.mark.parametrize("status", ["stopped", "missing", "unhealthy"])
def test_start_keeps_a_healthy_container_and_repairs_runtime_state(setup, status):
    _, runtime, app = setup
    client, running = ready(app)
    assert runtime.starts == 1
    first = client.post(ITEM + "/start", headers=AUTH)
    assert first.json == running
    assert runtime.starts == 1

    key = next(iter(runtime.states))
    runtime.states[key] = status
    assert client.post(ITEM + "/start", headers=AUTH).json["status"] == "running"
    assert runtime.starts == 2
    assert client.post(ITEM + "/restart", headers=AUTH).json["status"] == "running"
    assert runtime.starts == 3
    assert runtime.restarts == 1
    assert client.post(ITEM + "/stop", headers=AUTH).json["status"] == "stopped"
    assert client.post(ITEM + "/restart", headers=AUTH).json["status"] == "running"
    assert runtime.starts == 4
    assert runtime.restarts == 1


def test_abandoned_file_staging_is_removed_without_changing_active_release(setup):
    cfg, _, app = setup
    client, active = ready(app)
    release = cfg.users / active["mounted_folder"]
    abandoned_revision = release.parent / "0123456789abcdef"
    abandoned_revision.mkdir()
    interrupted_copy = release.parent / ".release-interrupted"
    interrupted_copy.mkdir()
    (interrupted_copy / "partial.txt").write_bytes(b"partially staged")

    assert client.get(ITEM, headers=AUTH).json == active
    assert release.is_dir()
    assert not abandoned_revision.exists()
    assert not interrupted_copy.exists()
