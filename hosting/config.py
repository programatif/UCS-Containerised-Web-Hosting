"""Host settings, private state and the service-to-service API key."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile

PACKAGE = Path(__file__).resolve().parent.parent
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


@dataclass(frozen=True)
class Config:
    state: Path
    users: Path
    domain: str
    api_port: int
    edge_port: int
    max_containers: int

    @classmethod
    def from_env(cls):
        state = Path(os.environ.get("UCS_STATE_DIR", "~/.local/state/ucs-container-backend")).expanduser().resolve()
        users = Path(os.environ.get("UCS_USERS_ROOT", state / "users")).expanduser().resolve()
        domain = os.environ.get("UCS_SITE_DOMAIN", "localhost").lower()
        if not domain or len(domain) > 190 or not all(DNS_LABEL.fullmatch(part) for part in domain.split(".")):
            raise ValueError("UCS_SITE_DOMAIN must be a DNS suffix, such as localhost or sites.example.edu.")
        if (state.is_relative_to(PACKAGE) or users.is_relative_to(PACKAGE)
                or state.is_relative_to(users) or users == Path("/")):
            raise ValueError("Choose a separate private state directory and a dedicated users directory outside the code.")
        api_port = int(os.environ.get("UCS_API_PORT", "5060"))
        edge_port = int(os.environ.get("UCS_EDGE_PORT", "8090"))
        maximum = int(os.environ.get("UCS_MAX_CONTAINERS", "3"))
        if not (1 <= api_port <= 65535 and 1 <= edge_port <= 65535 and api_port != edge_port):
            raise ValueError("Use different valid ports for the API and the site proxy.")
        if not 1 <= maximum <= 1000:
            raise ValueError("UCS_MAX_CONTAINERS must be between 1 and 1000.")
        return cls(state, users, domain, api_port, edge_port, maximum)

    @property
    def key_file(self):
        return self.state / "api.key"

    def site_url(self, hostname):
        return (f"http://{hostname}:{self.edge_port}" if hostname.endswith(".localhost")
                else f"https://{hostname}")

    def initialise(self):
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        state_stat = self.state.lstat()
        if not stat.S_ISDIR(state_stat.st_mode) or state_stat.st_uid != os.getuid() or state_stat.st_mode & 0o077:
            raise ValueError("The private state directory must belong to this operator and have mode 700.")
        self.users.mkdir(mode=0o700, parents=True, exist_ok=True)
        (self.state / "locks").mkdir(mode=0o700, exist_ok=True)
        if not self.key_file.exists():
            # Publish the entire key at once, even if two operators run init.
            with tempfile.NamedTemporaryFile(dir=self.state) as key:
                key.write(secrets.token_hex(32).encode("ascii"))
                key.flush()
                os.fsync(key.fileno())
                try:
                    os.link(key.name, self.key_file)
                except FileExistsError:
                    pass
        self.read_key()

    def read_key(self):
        try:
            info = self.key_file.lstat()
        except FileNotFoundError:
            raise ValueError("Run python manage.py init in this installation first.") from None
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Keep the API key in its private, operator-owned file (mode 600).")
        key = self.key_file.read_bytes()
        if not re.fullmatch(rb"[0-9a-f]{64}", key):
            raise ValueError("The private API key is invalid.")
        return key
