"""Check the runtime's approval and ownership guards without a Docker host."""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from hosting import runtime


@pytest.fixture
def site(tmp_path):
    manager = runtime.Runtime(tmp_path / "control", 8090)
    record = {
        "stack": "static",
        "user_id": "student",
        "container_id": "portfolio",
        "key": "0123456789abcdef",
        "hostname": "portfolio-0123456789abcdef.localhost",
        "settings": {"mount_folder": "site", "cpus": 0.5, "memory_mb": 256},
        "mounts": {"site": "fedcba9876543210"},
    }
    directory = tmp_path / "student" / "portfolio"
    source = directory / "mounts" / "site" / record["mounts"]["site"]
    source.mkdir(parents=True)
    return manager, record, directory, source


def test_runtime_refuses_an_edited_compose_before_using_docker(site, monkeypatch):
    manager, record, directory, source = site
    compose = manager.write_compose(directory, record, source)
    with compose.open("a", encoding="utf-8") as stream:
        stream.write("# Changed outside the controller\n")
    engine = Mock()
    monkeypatch.setattr(runtime, "_engine", engine)

    with pytest.raises(RuntimeError, match="differs from the approved"):
        manager.start(directory, record)
    engine.assert_not_called()


def test_runtime_leaves_a_container_with_foreign_ownership_untouched(site, monkeypatch):
    manager, record, directory, _ = site
    labels = {
        runtime.STATE_LABEL: "/another-installation",
        runtime.INSTANCE_LABEL: manager.instance,
        runtime.KIND_LABEL: "site",
        runtime.KEY_LABEL: record["key"],
        runtime.USER_LABEL: record["user_id"],
        runtime.CONTAINER_LABEL: record["container_id"],
    }
    foreign = SimpleNamespace(attrs={"Config": {"Labels": labels}}, status="running", stop=Mock())
    client = SimpleNamespace(containers=Mock())
    client.containers.get.return_value = foreign
    manager.routes.mkdir(parents=True)
    route = manager.routes / (record["key"] + ".yml")
    route.write_text("current route")

    @contextmanager
    def fake_engine():
        yield client, "unix:///unused"

    monkeypatch.setattr(runtime, "_engine", fake_engine)
    with pytest.raises(RuntimeError, match="belongs to another"):
        manager.stop(directory, record)
    foreign.stop.assert_not_called()
    assert route.read_text() == "current route"
