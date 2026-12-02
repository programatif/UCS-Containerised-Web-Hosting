"""User directories, saved Compose settings and recoverable Docker changes."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile

from .files import (
    RELEASE_STAGING_PREFIX, copy_release, ensure_entrypoint, list_files, read_file,
    seed_release, stage_change, stage_zip,
)
from .uploads import ENTRYPOINTS, Problem

ID = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?")
REVISION = re.compile(r"[0-9a-f]{16}")
MOUNT_LIMIT = 8


def identifier(value, field):
    if not isinstance(value, str) or not value.isascii() or not ID.fullmatch(value.lower()):
        raise Problem(400, f"{field} must be 1–40 letters, digits or internal hyphens.")
    return value.lower()


def fields(value, allowed):
    if not isinstance(value, dict) or not set(value) <= set(allowed):
        raise Problem(400, "Send a JSON object containing only the documented fields.")


def settings(base, patch):
    fields(patch, base)
    result = {**base, **patch}
    result["subdomain"] = identifier(result["subdomain"], "subdomain")
    result["mount_folder"] = identifier(result["mount_folder"], "mount_folder")
    cpu, memory = result["cpus"], result["memory_mb"]
    if type(cpu) not in (float, int) or not 0.1 <= cpu <= 4:
        raise Problem(400, "cpus must be a number from 0.1 to 4.")
    result["cpus"] = round(cpu, 3)
    if type(memory) is not int or not 64 <= memory <= 1024:
        raise Problem(400, "memory_mb must be an integer from 64 to 1024.")
    return result


def save_json(path, data):
    # A reader sees the previous complete record or the new complete record.
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(data, stream, separators=(",", ":"), allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


class Store:
    def __init__(self, config, runtime):
        self.config = config
        self.runtime = runtime

    @contextmanager
    def locked(self, uid):
        uid = identifier(uid, "user_id")
        # This lock also covers Docker work for this user across API workers.
        with (self.config.state / "locks" / (uid + ".lock")).open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield uid

    def user_dir(self, uid):
        directory = self.config.users / identifier(uid, "user_id")
        if not directory.exists() and not directory.is_symlink():
            raise Problem(404, "User directory not found. Provision the user first.")
        marker = directory / ".ucs-user.json"
        if directory.is_symlink() or not directory.is_dir() or marker.is_symlink() or not marker.is_file():
            raise Problem(409, "This user directory is not managed by this installation.")
        if json.loads(marker.read_text()) != {"user_id": uid, "installation": str(self.config.state)}:
            raise Problem(409, "This user directory belongs to another installation.")
        return directory

    def add_user(self, uid):
        directory = self.config.users / uid
        created = not (directory.is_symlink() or directory.exists())
        if created:
            with tempfile.TemporaryDirectory(prefix=".ucs-user-", dir=self.config.users) as temp:
                staged = Path(temp) / uid
                staged.mkdir(mode=0o700)
                save_json(staged / ".ucs-user.json", {"user_id": uid, "installation": str(self.config.state)})
                staged.rename(directory)
        self.user_dir(uid)
        return {"user_id": uid, "directory": uid}, 201 if created else 200

    @staticmethod
    def mount(directory, record):
        folder = record["settings"]["mount_folder"]
        return directory / "mounts" / folder / record["mounts"][folder]

    @staticmethod
    def clean(directory, record):
        mounts = directory / "mounts"
        for folder in mounts.iterdir():
            if folder.is_symlink() or not folder.is_dir():
                raise OSError("Unexpected object in managed mounts.")
            keep = record["mounts"].get(folder.name)
            for rev in folder.iterdir():
                if rev.name != keep and (
                    REVISION.fullmatch(rev.name) or rev.name.startswith(RELEASE_STAGING_PREFIX)
                ):
                    shutil.rmtree(rev)
            if keep is None:
                folder.rmdir()

    def apply(self, directory, record, *, restart=False):
        mount = self.mount(directory, record)
        if record["running"]:
            ensure_entrypoint(mount, record["stack"])
        self.runtime.write_compose(directory, record, mount)
        if record["running"]:
            self.runtime.start(directory, record, restart=restart)
        else:
            self.runtime.stop(directory, record)

    def erase(self, directory, record):
        # Docker cleanup must finish before the last ownership record disappears.
        self.runtime.remove(directory, record)
        tombstone = directory.parent / (".ucs-removed-" + record["key"])
        directory.rename(tombstone)
        shutil.rmtree(tombstone)

    def load(self, uid, cid):
        cid = identifier(cid, "container_id")
        directory = self.user_dir(uid) / cid
        path = directory / "record.json"
        if directory.is_symlink() or path.is_symlink():
            raise Problem(409, "Unexpected link in the container directory.")
        if not path.is_file():
            raise Problem(404, "Container not found for this user.")
        record = json.loads(path.read_text())
        if (record.get("user_id") != uid or record.get("container_id") != cid
                or record.get("installation") != str(self.config.state)):
            raise Problem(409, "This directory belongs to another container.")
        pending = record.pop("pending", None)
        if pending == "delete":
            self.erase(directory, record)
            raise Problem(404, "Container was removed.")
        if pending == "restore":
            self.apply(directory, record)
            save_json(path, record)
        self.clean(directory, record)
        return directory, record

    def records(self, uid):
        root = self.user_dir(uid)
        result = []
        for directory in sorted(root.iterdir()):
            if directory.name.startswith(".ucs-removed-") and REVISION.fullmatch(directory.name[13:]):
                shutil.rmtree(directory)
            elif ID.fullmatch(directory.name) and not directory.is_symlink() and (directory / "record.json").is_file():
                try:
                    _, rec = self.load(uid, directory.name)
                except Problem as exc:
                    if exc.status == 404:
                        continue
                    raise
                result.append(rec)
        return result

    def view(self, record, status=None):
        uid, cid = record["user_id"], record["container_id"]
        directory = self.config.users / uid / cid
        return {
            "user_id": uid, "container_id": cid, "stack": record["stack"], "settings": record["settings"],
            "status": status if status is not None else self.runtime.status(record),
            "desired": "running" if record["running"] else "stopped", "hostname": record["hostname"],
            "url": self.config.site_url(record["hostname"]), "directory": f"{uid}/{cid}",
            "compose_file": f"{uid}/{cid}/docker-compose.yaml",
            "mounted_folder": self.mount(directory, record).relative_to(self.config.users).as_posix(),
            "revision": record["mounts"][record["settings"]["mount_folder"]],
        }

    def create(self, uid, body):
        fields(body, ("container_id", "stack", "settings"))
        cid = identifier(body.get("container_id", secrets.token_hex(6)), "container_id")
        stack = body.get("stack", "static")
        if not isinstance(stack, str) or stack not in ENTRYPOINTS:
            raise Problem(400, "Choose static, php, python or dotnet.")
        opts = settings({"subdomain": cid, "cpus": 0.5, "memory_mb": 256, "mount_folder": "site"},
                        body.get("settings", {}))
        root = self.user_dir(uid)
        existing = self.records(uid)
        final = root / cid
        if final.exists() or final.is_symlink():
            raise Problem(409, "This container ID already exists for this user.")
        if len(existing) >= self.config.max_containers:
            raise Problem(409, "This user has reached the container limit.")
        key, rev = secrets.token_hex(8), secrets.token_hex(8)
        record = {"installation": str(self.config.state), "user_id": uid, "container_id": cid, "key": key,
                  "stack": stack, "settings": opts, "hostname": f"{opts['subdomain']}-{key}.{self.config.domain}",
                  "mounts": {opts["mount_folder"]: rev}, "running": True}
        with tempfile.TemporaryDirectory(prefix=".ucs-container-", dir=root) as temp:
            staged = Path(temp) / cid
            source = self.mount(staged, record)
            source.mkdir(parents=True)
            seed_release(stack, source)
            save_json(staged / "record.json", dict(record, pending="delete"))
            staged.rename(final)
        try:
            self.apply(final, record)
            save_json(final / "record.json", record)
        except (OSError, RuntimeError, Problem, ValueError):
            self.erase(final, record)
            raise
        return self.view(record, "running")

    def commit(self, directory, old, new, *, restart=False):
        path = directory / "record.json"
        # A crash or failed start rolls back to the prior settings and release.
        save_json(path, dict(old, pending="restore"))
        try:
            self.apply(directory, new, restart=restart)
            save_json(path, new)
        except (OSError, RuntimeError, Problem, ValueError):
            self.apply(directory, old)
            save_json(path, old)
            self.clean(directory, old)
            raise
        self.clean(directory, new)
        return self.view(new, "running" if new["running"] else "stopped")

    def lifecycle(self, uid, cid, action):
        directory, record = self.load(uid, cid)
        if action == "delete":
            save_json(directory / "record.json", dict(record, pending="delete"))
            self.erase(directory, record)
            return None
        if action == "start" and record["running"] and self.runtime.status(record) == "running":
            return self.view(record, "running")
        return self.commit(directory, record, dict(record, running=action != "stop"),
                           restart=action == "restart" and record["running"])

    @staticmethod
    def stage(directory, folder):
        rev = secrets.token_hex(8)
        target = directory / "mounts" / folder / rev
        target.mkdir(parents=True)
        return rev, target

    def configure(self, uid, cid, patch):
        directory, old = self.load(uid, cid)
        if not patch:
            raise Problem(400, "Supply at least one Compose setting.")
        opts = settings(old["settings"], patch)
        if opts == old["settings"]:
            return self.view(old)
        folder = opts["mount_folder"]
        mounts = dict(old["mounts"])
        if folder not in mounts:
            if len(mounts) >= MOUNT_LIMIT:
                raise Problem(409, "A container supports up to eight named mount folders.")
            rev, target = self.stage(directory, folder)
            copy_release(self.mount(directory, old), target)
            mounts[folder] = rev
        hostname = old["hostname"]
        if opts["subdomain"] != old["settings"]["subdomain"]:
            hostname = f"{opts['subdomain']}-{old['key']}.{self.config.domain}"
        return self.commit(directory, old, dict(old, settings=opts, mounts=mounts, hostname=hostname))

    def files(self, uid, cid, path=None):
        directory, record = self.load(uid, cid)
        root = self.mount(directory, record)
        revision = root.name
        if path is None:
            return {"files": list_files(root), "revision": revision}
        return read_file(root, record["stack"], path), revision

    def update_files(self, uid, cid, path=None, data=None, archive=None, expected=None):
        directory, old = self.load(uid, cid)
        source = self.mount(directory, old)
        if expected is not None and expected != source.name:
            raise Problem(412, "The files have changed. Read the current revision and retry.")
        folder = old["settings"]["mount_folder"]
        rev, target = self.stage(directory, folder)
        try:
            if archive is not None:
                stage_zip(archive, target, old["stack"])
            else:
                stage_change(source, target, old["stack"], path, data)
            if old["running"]:
                ensure_entrypoint(target, old["stack"])
        except Exception:
            shutil.rmtree(target)
            raise
        return self.commit(directory, old, dict(old, mounts={**old["mounts"], folder: rev}))
