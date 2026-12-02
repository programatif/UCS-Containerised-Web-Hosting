"""Render approved tenant Compose files and control their local Docker resources."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
from string import Template
import subprocess
import tempfile

import docker
import yaml


ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"
COMPOSE_FILE = "docker-compose.yaml"
EDGE = ROOT / "edge" / "compose.yml"
STACKS = ("static", "php", "python", "dotnet")
STATE_LABEL = "org.ucs.hosting.state"
INSTANCE_LABEL = "org.ucs.hosting.instance"
KIND_LABEL = "org.ucs.hosting.kind"
KEY_LABEL = "org.ucs.hosting.key"
USER_LABEL = "org.ucs.hosting.user"
CONTAINER_LABEL = "org.ucs.hosting.container"
SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?")
KEY = re.compile(r"[a-f0-9]{16}")
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _checked(value, pattern, description):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"Invalid {description}.")
    return value


def _read_template(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _fill(value, fields):
    """Fill trusted template fields after parsing YAML, preserving scalar types."""
    if isinstance(value, dict):
        return {_fill(k, fields): _fill(v, fields) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(item, fields) for item in value]
    if isinstance(value, str) and "$" in value:
        if value.startswith("${") and value.endswith("}") and value[2:-1] in fields:
            return fields[value[2:-1]]
        return Template(value).substitute(fields)
    return value


def _literal_path(path):
    # Compose interprets dollar signs even after our YAML has been rendered.
    return str(path).replace("$", "$$")


def _yaml(document):
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def _atomic_write(target, content, mode=0o600):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent, suffix=".tmp", delete=False
    ) as temp:
        temporary_path = Path(temp.name)
        try:
            os.fchmod(temp.fileno(), mode)
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
            temporary_path.replace(target)
        finally:
            temporary_path.unlink(missing_ok=True)


def _cli(*args, env=None, timeout=90):
    try:
        result = subprocess.run(
            ["docker", *args], cwd=ROOT, env=env, text=True, capture_output=True,
            timeout=timeout, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        # CLI diagnostics may include host paths and credentials.
        raise RuntimeError("Docker operation failed. Check the local engine, images and ports.") from None
    return result.stdout.strip()


@contextmanager
def _engine():
    endpoint = os.environ.get("DOCKER_HOST") or _cli(
        "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
    )
    if not endpoint.startswith("unix://"):
        raise RuntimeError("The controller requires a local Unix Docker socket.")
    client = None
    try:
        client = docker.DockerClient(base_url=endpoint, timeout=20)
        yield client, endpoint
    except docker.errors.DockerException:
        raise RuntimeError("Could not operate the local Docker engine.") from None
    finally:
        if client is not None:
            client.close()


def _docker_env(endpoint):
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    env.pop("DOCKER_CONTEXT", None)
    env["DOCKER_HOST"] = endpoint
    return env


def _compose(endpoint, project, path, *args):
    _cli("compose", "--env-file", os.devnull, "-p", project, "-f", str(path),
         *args, env=_docker_env(endpoint))


def _route_from_labels(site):
    name = site["container_name"]
    labels = site["labels"]
    router = f"traefik.http.routers.{name}"
    service = labels[f"{router}.service"]
    port = labels[f"traefik.http.services.{service}.loadbalancer.server.port"]
    return {"http": {
        "routers": {name: {
            "rule": labels[f"{router}.rule"],
            "entryPoints": labels[f"{router}.entrypoints"].split(","),
            "service": service,
        }},
        "services": {service: {"loadBalancer": {
            "servers": [{"url": f"http://{name}:{port}"}],
        }}},
    }}


def _join(network, edge):
    network.reload()
    if not network.attrs.get("Internal"):
        raise RuntimeError("The tenant network must be internal.")
    if edge.id in (network.attrs.get("Containers") or {}):
        return
    try:
        network.connect(edge)
    except docker.errors.APIError:
        # Another controller worker may have connected the same proxy.
        network.reload()
        if edge.id not in (network.attrs.get("Containers") or {}):
            raise


class Runtime:
    def __init__(self, state: Path, edge_port: int):
        if type(edge_port) is not int or not 1 <= edge_port <= 65535:
            raise ValueError("Invalid edge port.")
        self.state = Path(state).expanduser().resolve()
        self.routes = self.state / "routes"
        self.edge_port = edge_port
        self.instance = hashlib.sha256(os.fsencode(self.state)).hexdigest()[:12]
        self.prefix = f"ucs-{self.instance}"
        self.edge_name = f"{self.prefix}-edge"
        self.ingress_name = f"{self.prefix}-ingress"

    def _directory(self, directory, record):
        user_id = _checked(record.get("user_id"), SLUG, "user ID")
        container_id = _checked(record.get("container_id"), SLUG, "container ID")
        _checked(record.get("key"), KEY, "container key")
        directory = Path(os.path.abspath(directory))
        if (directory.name != container_id or directory.parent.name != user_id
                or directory.resolve() != directory):
            raise ValueError("Invalid container directory.")
        return directory

    def _document(self, directory, record, source):
        stack = record.get("stack")
        if stack not in STACKS:
            raise ValueError("Invalid stack.")
        settings = record["settings"]
        folder = _checked(settings["mount_folder"], SLUG, "mount folder")
        revision = _checked(record["mounts"].get(folder), KEY, "mount revision")
        expected = directory / "mounts" / folder / revision
        source = Path(os.path.abspath(source))
        if source != expected or source.resolve() != expected or not source.is_dir():
            raise ValueError("Invalid mount source directory.")
        hostname = record.get("hostname")
        if (not isinstance(hostname, str) or len(hostname) > 253
                or not all(DNS_LABEL.fullmatch(part) for part in hostname.split("."))):
            raise ValueError("Invalid site hostname.")
        cpus, memory = settings["cpus"], settings["memory_mb"]
        if (type(cpus) not in (int, float) or not 0.1 <= cpus <= 4
                or type(memory) is not int or not 64 <= memory <= 1024):
            raise ValueError("Invalid container resource limits.")

        document = _read_template(TEMPLATES / COMPOSE_FILE)
        site = document["services"]["site"]
        profile = _read_template(TEMPLATES / f"{stack}.yml")["services"]["site"]
        for setting in ("image", "entrypoint", "healthcheck"):
            site[setting] = profile[setting]
        site["environment"].update(profile.get("environment", {}))
        site["volumes"].extend(profile.get("volumes", []))
        key = record["key"]
        return _fill(document, {
            "project": f"{self.prefix}-{key}", "site": f"{self.prefix}-site-{key}",
            "network": f"{self.prefix}-net-{key}", "state": _literal_path(self.state),
            "instance": self.instance, "key": key, "user_id": record["user_id"],
            "container_id": record["container_id"], "hostname": hostname, "cpus": cpus,
            "memory_mb": memory, "source": _literal_path(source),
            "config": _literal_path(TEMPLATES / "config"),
        })

    def write_compose(self, directory: Path, record: dict, source: Path) -> Path:
        directory = self._directory(directory, record)
        target = directory / COMPOSE_FILE
        _atomic_write(target, _yaml(self._document(directory, record, source)))
        return target

    def _approved(self, directory, record):
        folder = _checked(record["settings"]["mount_folder"], SLUG, "mount folder")
        revision = _checked(record["mounts"].get(folder), KEY, "mount revision")
        expected = self._document(directory, record, directory / "mounts" / folder / revision)
        saved = directory / COMPOSE_FILE
        if saved.is_symlink() or not saved.is_file():
            raise RuntimeError("The generated Compose file is missing.")
        approved = _yaml(expected)
        with saved.open(encoding="utf-8") as stream:
            contents = stream.read(len(approved) + 1)
        if contents != approved:
            raise RuntimeError("The Compose file differs from the approved container settings.")
        return yaml.safe_load(contents)

    def _labels(self, kind, record=None):
        labels = {STATE_LABEL: str(self.state), INSTANCE_LABEL: self.instance, KIND_LABEL: kind}
        if record is not None:
            labels.update({KEY_LABEL: record["key"], USER_LABEL: record["user_id"],
                           CONTAINER_LABEL: record["container_id"]})
        return labels

    def _check_owner(self, obj, kind, record=None):
        labels = obj.attrs.get("Config", {}).get("Labels") or obj.attrs.get("Labels") or {}
        if any(labels.get(k) != v for k, v in self._labels(kind, record).items()):
            raise RuntimeError("A Docker resource belongs to another installation or container.")

    def _owned(self, collection, name, kind, record=None):
        try:
            obj = collection.get(name)
        except docker.errors.NotFound:
            return None
        self._check_owner(obj, kind, record)
        return obj

    def _check_project(self, client, project, kind, record=None):
        # Compose selects its containers by project labels as well as by name.
        for obj in client.containers.list(all=True, filters={"label": f"com.docker.compose.project={project}"}):
            self._check_owner(obj, kind, record)

    def _prepare_routes(self):
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.routes.is_symlink():
            raise RuntimeError("Invalid proxy route directory.")
        self.routes.mkdir(exist_ok=True)
        self.routes.chmod(0o755)  # The unprivileged proxy reads this directory only.

    def start(self, directory: Path, record: dict, *, restart: bool = False):
        directory = self._directory(directory, record)
        document = self._approved(directory, record)
        site = document["services"]["site"]
        network_name = site["labels"]["traefik.docker.network"]
        with _engine() as (client, endpoint):
            edge = self._owned(client.containers, self.edge_name, "edge")
            if edge is None or edge.status != "running":
                raise RuntimeError("Start the local proxy before starting a site.")
            existing = self._owned(client.containers, site["container_name"], "site", record)
            self._owned(client.networks, network_name, "tenant", record)
            self._check_project(client, document["name"], "site", record)
            self._prepare_routes()
            route = self.routes / f"{record['key']}.yml"
            route.unlink(missing_ok=True)
            if existing is not None:
                if existing.status == "paused":
                    existing.unpause()
                    existing.reload()
                health = existing.attrs["State"].get("Health", {}).get("Status")
                if existing.status == "running" and (restart or health == "unhealthy"):
                    existing.restart(timeout=5)
            # Compose reuses a stopped site unless the approved settings changed.
            _compose(endpoint, document["name"], directory / COMPOSE_FILE,
                     "up", "-d", "--no-build", "--pull", "never",
                     "--wait", "--wait-timeout", "45", "site")
            network = self._owned(client.networks, network_name, "tenant", record)
            if network is None:
                raise RuntimeError("Docker did not create the private tenant network.")
            _join(network, edge)
            _atomic_write(route, _yaml(_route_from_labels(site)), 0o644)

    def stop(self, directory: Path, record: dict):
        self._directory(directory, record)
        key = record["key"]
        with _engine() as (client, _):
            site = self._owned(client.containers, f"{self.prefix}-site-{key}", "site", record)
            (self.routes / f"{key}.yml").unlink(missing_ok=True)
            if site is not None and site.status not in ("exited", "created", "dead"):
                if site.status == "paused":
                    site.unpause()
                site.stop(timeout=5)

    def remove(self, directory: Path, record: dict):
        self._directory(directory, record)
        key = record["key"]
        with _engine() as (client, _):
            site = self._owned(client.containers, f"{self.prefix}-site-{key}", "site", record)
            network = self._owned(client.networks, f"{self.prefix}-net-{key}", "tenant", record)
            (self.routes / f"{key}.yml").unlink(missing_ok=True)
            if site is not None:
                site.remove(force=True, v=True)
            if network is not None:
                edge = self._owned(client.containers, self.edge_name, "edge")
                network.reload()
                if edge is not None and edge.id in (network.attrs.get("Containers") or {}):
                    network.disconnect(edge)
                network.remove()

    def status(self, record: dict) -> str:
        key = _checked(record.get("key"), KEY, "container key")
        with _engine() as (client, _):
            site = self._owned(client.containers, f"{self.prefix}-site-{key}", "site", record)
            if site is None:
                return "missing"
            if site.status in ("exited", "created"):
                return "stopped"
            if site.status != "running":
                return site.status
            health = site.attrs["State"].get("Health", {}).get("Status", "starting")
            return "running" if health == "healthy" else health

    def ensure_edge(self):
        self._prepare_routes()
        project = self.edge_name
        edge_file = self.state / "edge-compose.yaml"
        document = _fill(_read_template(EDGE), {
            "project": project, "edge": self.edge_name, "ingress": self.ingress_name,
            "instance": self.instance, "state": _literal_path(self.state),
            "routes": _literal_path(self.routes), "edge_port": str(self.edge_port),
        })
        _atomic_write(edge_file, _yaml(document))
        with _engine() as (client, endpoint):
            self._owned(client.containers, self.edge_name, "edge")
            self._owned(client.networks, self.ingress_name, "ingress")
            self._check_project(client, project, "edge")
            _compose(endpoint, project, edge_file, "up", "-d", "--no-build", "--pull", "never", "--wait", "proxy")
            edge = self._owned(client.containers, self.edge_name, "edge")
            if edge is None:
                raise RuntimeError("Docker did not start the local proxy.")
            filters = {"label": [f"{STATE_LABEL}={self.state}", f"{KIND_LABEL}=tenant",
                                 f"{INSTANCE_LABEL}={self.instance}"]}
            for network in client.networks.list(filters=filters):
                key = network.attrs.get("Labels", {}).get(KEY_LABEL, "")
                if KEY.fullmatch(key) and network.name == f"{self.prefix}-net-{key}":
                    _join(network, edge)

    def stop_edge(self):
        with _engine() as (client, _):
            edge = self._owned(client.containers, self.edge_name, "edge")
            ingress = self._owned(client.networks, self.ingress_name, "ingress")
            if edge is not None:
                edge.remove(force=True, v=True)
            if ingress is not None:
                ingress.remove()


def prepare():
    """Reuse installed images. Only the operator's prepare command can fetch or build."""
    profiles = [_read_template(TEMPLATES / f"{stack}.yml")["services"]["site"]["image"]
                for stack in ("static", "php", "dotnet")]
    profiles.append(_read_template(EDGE)["services"]["proxy"]["image"])
    python_image = _read_template(TEMPLATES / "python.yml")["services"]["site"]["image"]
    with _engine() as (client, endpoint):
        env = _docker_env(endpoint)
        for image in [*profiles, python_image]:
            try:
                client.images.get(image)
            except docker.errors.NotFound:
                if image == python_image:
                    _cli("build", "-t", image, str(TEMPLATES / "python-image"), env=env, timeout=600)
                else:
                    _cli("pull", image, env=env, timeout=600)
