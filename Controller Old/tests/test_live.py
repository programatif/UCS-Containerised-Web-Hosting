"""Opt-in acceptance suite for the public API and disposable local Docker sites."""
from contextlib import closing
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit
import zipfile

import docker
import pytest
import requests
import yaml


pytestmark = pytest.mark.skipif(os.environ.get("UCS_LIVE_TESTS") != "1",
                               reason="set UCS_LIVE_TESTS=1 to run against local Docker")

ROOT = Path(__file__).resolve().parents[1]
STARTER_MESSAGES = {
    "static": b"Hello from a UCS static site",
    "php": b"Hello from UCS PHP",
    "python": b"Hello from UCS Python",
    "dotnet": b"Hello from UCS C#",
}


def free_ports():
    with socket.socket() as api, socket.socket() as edge:
        api.bind(("127.0.0.1", 0))
        edge.bind(("127.0.0.1", 0))
        return api.getsockname()[1], edge.getsockname()[1]


def eventually(check, seconds=20):
    deadline = monotonic() + seconds
    while True:
        try:
            return check()
        except (AssertionError, requests.RequestException):
            if monotonic() >= deadline:
                raise
            sleep(0.25)


@dataclass
class LiveBackend:
    http: requests.Session
    docker: docker.DockerClient
    api_port: int
    edge_port: int
    users: Path
    token: str
    env: dict

    def api(self, method, path, expected=200, *, authenticate=True, headers=None, **kwargs):
        headers = dict(headers or {})
        if authenticate:
            headers["Authorization"] = "Bearer " + self.token
        response = self.http.request(
            method, f"http://127.0.0.1:{self.api_port}{path}",
            headers=headers, timeout=90, **kwargs,
        )
        assert response.status_code == expected, (method, path, response.status_code, response.text)
        return response

    def cli_status(self, item):
        result = subprocess.check_output(
            [sys.executable, str(ROOT / "client.py"), "GET", item],
            cwd=ROOT, env=self.env, text=True, timeout=15,
        )
        return json.loads(result)

    def site(self, url, expected=200, text=None, path="/"):
        parsed = urlsplit(url)
        assert parsed.scheme == "http"
        assert parsed.port == self.edge_port
        assert parsed.hostname.endswith(".localhost")

        def visit():
            # Connect to loopback with the hostname from the URL. This also works
            # on systems that resolve only localhost itself.
            response = self.http.get(f"http://127.0.0.1:{self.edge_port}{path}",
                                     headers={"Host": parsed.netloc}, timeout=3)
            assert response.status_code == expected, (url, path, response.status_code, response.text)
            if text is not None:
                assert text in response.content, response.content
            return response

        return eventually(visit)

    def compose(self, item, record):
        response = self.api("GET", item + "/compose")
        path = self.users / record["compose_file"]
        assert response.content == path.read_bytes()
        return yaml.safe_load(response.content)

    def inspect_site(self, document, record):
        service = document["services"]["site"]
        name = service["container_name"]
        container = self.docker.containers.get(name)
        actual = container.attrs
        labels = actual["Config"]["Labels"]
        rule = f"traefik.http.routers.{name}.rule"
        assert labels[rule] == service["labels"][rule] == f"Host(`{record['hostname']}`)"
        assert labels["com.docker.compose.project"] == document["name"]
        assert labels["org.ucs.hosting.user"] == record["user_id"]
        assert labels["org.ucs.hosting.container"] == record["container_id"]
        assert actual["State"]["Health"]["Status"] == "healthy"
        limits = actual["HostConfig"]
        assert limits["NanoCpus"] == round(record["settings"]["cpus"] * 10**9)
        assert limits["Memory"] == record["settings"]["memory_mb"] * 1024**2
        assert not limits["PortBindings"]
        project_mount, = [m for m in actual["Mounts"] if m["Destination"] == "/srv/site"]
        mount_source = self.users / record["mounted_folder"]
        assert Path(project_mount["Source"]).resolve() == mount_source
        assert project_mount["Type"] == "bind" and not project_mount["RW"]
        network_name = labels["traefik.docker.network"]
        assert list(actual["NetworkSettings"]["Networks"]) == [network_name]
        assert self.docker.networks.get(network_name).attrs["Internal"]
        return container


@pytest.fixture(scope="module")
def live_backend():
    with TemporaryDirectory(prefix="ucs-live-") as folder:
        yield from run_backend(Path(folder).resolve())


def run_backend(base):
    state = base / "control"
    users = base / "user-folders"
    api_port, edge_port = free_ports()
    endpoint = os.environ.get("DOCKER_HOST") or subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        text=True, timeout=10,
    ).strip()
    assert endpoint.startswith("unix://"), "The live suite requires a local Docker socket."
    env = {
        **os.environ,
        "DOCKER_HOST": endpoint,
        "UCS_STATE_DIR": str(state),
        "UCS_USERS_ROOT": str(users),
        "UCS_SITE_DOMAIN": "localhost",
        "UCS_API_PORT": str(api_port),
        "UCS_EDGE_PORT": str(edge_port),
        "UCS_MAX_CONTAINERS": "4",
        "NO_PROXY": "*",
        "no_proxy": "*",
    }
    env.pop("DOCKER_CONTEXT", None)
    command = [sys.executable, str(ROOT / "manage.py")]
    subprocess.run(command + ["init"], cwd=ROOT, env=env, check=True, timeout=15)
    subprocess.run(command + ["prepare"], cwd=ROOT, env=env, check=True, timeout=600)

    with requests.Session() as http, closing(docker.DockerClient(base_url=endpoint, timeout=15)) as engine:
        http.trust_env = False
        app = LiveBackend(http, engine, api_port, edge_port, users, (state / "api.key").read_text(), env)
        filters = {"label": f"org.ucs.hosting.state={state}"}
        with (base / "server.log").open("w+") as log:
            process = subprocess.Popen(command + ["serve"], cwd=ROOT, env=env,
                                       stdout=log, stderr=subprocess.STDOUT)
            try:
                def health():
                    assert process.poll() is None, f"Backend exited with {process.returncode}"
                    assert app.api("GET", "/health", authenticate=False).json() == {"status": "ok"}

                try:
                    eventually(health, seconds=45)
                except (AssertionError, requests.RequestException) as error:
                    log.seek(0)
                    pytest.fail(f"{error}\n{log.read()}")
                yield app
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                # Cleanup is scoped by the test's private state label, including
                # resources left behind when an assertion aborts the lifecycle.
                for container in engine.containers.list(all=True, filters=filters):
                    try:
                        container.remove(force=True, v=True)
                    except docker.errors.NotFound:
                        pass
                for network in engine.networks.list(filters=filters):
                    try:
                        network.remove()
                    except docker.errors.NotFound:
                        pass
                assert not engine.containers.list(all=True, filters=filters)
                assert not engine.networks.list(filters=filters)


@pytest.fixture(scope="module")
def provisioned_user(live_backend):
    uid = f"test-student-{secrets.token_hex(4)}"
    body = {"user_id": uid.upper()}
    live_backend.api("POST", "/api/users", 401, authenticate=False, json=body)
    response = live_backend.api("POST", "/api/users", 201, json=body)
    assert response.json() == {"user_id": uid, "directory": uid}
    assert (live_backend.users / uid).is_dir()
    assert live_backend.api("PUT", f"/api/users/{uid}").json() == response.json()
    return uid


@pytest.mark.parametrize("stack", STARTER_MESSAGES)
def test_runtime_lifecycle_over_real_http(live_backend, provisioned_user, stack):
    app, uid = live_backend, provisioned_user
    base = f"/api/users/{uid}/containers"
    cid = f"sample-{stack}"
    item = f"{base}/{cid}"
    creation = app.api("POST", base, 201, json={"container_id": cid, "stack": stack})
    record = creation.json()
    assert creation.headers["Location"] == item
    assert creation.headers["ETag"] == f'"{record["revision"]}"'
    assert record["directory"] == f"{uid}/{cid}"
    assert record["compose_file"] == f"{uid}/{cid}/docker-compose.yaml"
    assert (app.users / record["mounted_folder"]).is_relative_to(app.users / uid / cid / "mounts" / "site")
    assert record["status"] == record["desired"] == "running"
    assert app.api("GET", item).json() == record
    assert record in app.api("GET", base).json()["containers"]
    document = app.compose(item, record)
    original = app.inspect_site(document, record)
    app.site(record["url"], text=STARTER_MESSAGES[stack])

    app.api("POST", item + "/stop", 401, authenticate=False)
    app.api("DELETE", item, 401, authenticate=False)
    assert app.api("POST", item + "/start").json() == record
    assert app.docker.containers.get(original.name).id == original.id

    stopped = app.api("POST", item + "/stop").json()
    assert stopped["status"] == stopped["desired"] == "stopped"
    assert app.docker.containers.get(original.name).status == "exited"
    app.site(record["url"], expected=404)

    restarted = app.api("POST", item + "/restart").json()
    assert restarted["status"] == restarted["desired"] == "running"
    resumed = app.inspect_site(document, restarted)
    assert resumed.id == original.id and restarted["url"] == record["url"]
    assert resumed.attrs["State"]["StartedAt"] != original.attrs["State"]["StartedAt"]
    app.site(restarted["url"], text=STARTER_MESSAGES[stack])

    unchanged = app.api("POST", item + "/restart").json()
    restarted_site = app.inspect_site(document, unchanged)
    assert unchanged == restarted and restarted_site.id == resumed.id
    assert restarted_site.attrs["State"]["StartedAt"] != resumed.attrs["State"]["StartedAt"]
    app.site(unchanged["url"], text=STARTER_MESSAGES[stack])

    app.api("DELETE", item, 204)
    app.api("GET", item, 404)
    assert not (app.users / record["directory"]).exists()
    with pytest.raises(docker.errors.NotFound):
        app.docker.containers.get(original.name)
    with pytest.raises(docker.errors.NotFound):
        app.docker.networks.get(document["networks"]["tenant"]["name"])
    app.site(record["url"], expected=404)


def test_updated_labels_resources_mount_and_uploaded_site(live_backend, provisioned_user):
    app, uid = live_backend, provisioned_user
    base = f"/api/users/{uid}/containers"
    cid = "publish"
    item = f"{base}/{cid}"
    original = app.api("POST", base, 201, json={"container_id": cid}).json()
    details = app.cli_status(item)
    assert details["container_id"] == cid and details["url"] == original["url"]
    initial_document = app.compose(item, original)
    first_site = app.inspect_site(initial_document, original)
    app.site(original["url"], text=STARTER_MESSAGES["static"])

    changed = {"subdomain": "preview", "cpus": 0.75, "memory_mb": 192, "mount_folder": "preview"}
    response = app.api("PATCH", item + "/compose", json=changed).json()
    assert response["settings"] == changed
    assert response["url"] != original["url"]
    assert response["hostname"].startswith("preview-")
    assert (app.users / response["mounted_folder"]).is_relative_to(app.users / uid / cid / "mounts" / "preview")
    updated_document = app.compose(item, response)
    updated_site = app.inspect_site(updated_document, response)
    assert first_site.id != updated_site.id
    app.site(original["url"], expected=404)
    app.site(response["url"], text=STARTER_MESSAGES["static"])

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as project:
        project.writestr("public/index.html", "Uploaded project")
        project.writestr("public/readme.txt", "Original text")
    tag = app.api("GET", item + "/files").headers["ETag"]
    upload = app.api("PUT", item + "/archive", data=archive.getvalue(),
                     headers={"Content-Type": "application/zip", "If-Match": tag})
    assert upload.headers["ETag"] != tag
    uploaded = upload.json()
    assert uploaded["url"] == response["url"]
    assert uploaded["mounted_folder"] != response["mounted_folder"]
    assert not (app.users / response["mounted_folder"]).exists()
    app.site(uploaded["url"], text=b"Uploaded project")
    app.site(uploaded["url"], text=b"Original text", path="/readme.txt")

    listing = app.api("GET", item + "/files").json()
    assert [entry["path"] for entry in listing["files"]] == ["public/index.html", "public/readme.txt"]
    file_api = item + "/files/public/readme.txt"
    assert app.api("GET", file_api).content == b"Original text"
    edit = app.api("PUT", file_api, data=b"Edited text", headers={"If-Match": upload.headers["ETag"]})
    assert app.api("GET", file_api).content == b"Edited text"
    app.site(uploaded["url"], text=b"Edited text", path="/readme.txt")

    deleted = app.api("DELETE", file_api, headers={"If-Match": edit.headers["ETag"]}).json()
    app.api("GET", file_api, 404)
    app.site(uploaded["url"], expected=404, path="/readme.txt")
    app.site(uploaded["url"], text=b"Uploaded project")
    before_stop = app.inspect_site(app.compose(item, deleted), deleted)
    app.api("POST", item + "/stop")
    draft = app.api("PATCH", item + "/compose", json={"cpus": 1.25, "memory_mb": 224}).json()
    assert draft["status"] == draft["desired"] == "stopped"
    assert app.docker.containers.get(before_stop.name).id == before_stop.id
    app.site(uploaded["url"], expected=404)
    started = app.api("POST", item + "/restart").json()
    applied = app.inspect_site(app.compose(item, started), started)
    assert applied.id != before_stop.id
    assert started["settings"] == draft["settings"]
    app.site(started["url"], text=b"Uploaded project")

    app.api("DELETE", item, 204)
    app.site(uploaded["url"], expected=404)
    recreated = app.api("POST", base, 201, json={"container_id": cid}).json()
    assert recreated["url"] not in {original["url"], uploaded["url"]}
    app.site(recreated["url"], text=STARTER_MESSAGES["static"])
    app.api("DELETE", item, 204)
    assert app.api("GET", base).json() == {"containers": []}
