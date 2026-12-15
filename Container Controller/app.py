"""
UCS Container Controller: a FastAPI app for the Docker Swarm manager VM.

The hosting website calls it to deploy customer sites from ./templates, to
control their services and to edit their files. Each site has a folder in
DATA_ROOT that is mounted into its container, so file changes go live at once.
"""

import hmac
import os
import re
import shutil
import subprocess
import sys
from typing import Literal

import docker
import uvicorn
from docker.errors import DockerException, NotFound
from fastapi import FastAPI, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException

# ===== SETTINGS =====

API_KEY = os.environ.get("CONTROLLER_API_KEY", "")
if len(API_KEY) < 16:
    sys.exit("CONTROLLER_API_KEY is missing or shorter than 16 characters. Refusing to start.")

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
DATA_ROOT = os.environ.get("DATA_ROOT", "/var/lib/docker-stacks")
DEFAULT_DOMAIN = os.environ.get("DEFAULT_DOMAIN", "harrys-cv.me")
STACK_LABEL = "com.docker.stack.namespace"   # set by Docker on every stack service
MAX_UPLOAD = 50 * 1024 * 1024                # upload limit: 50 MB

# These values go into Docker names, Traefik rules and folder paths.
STACK_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,29}")
DOMAIN_RE = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
ACCOUNT_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
CPUS_RE = re.compile(r"\d{1,2}(\.\d{1,2})?")   # 0.5, 1, 1.25
RAM_RE = re.compile(r"[1-9]\d{0,4}[MG]")       # 256M, 1G

app = FastAPI(title="UCS Container Controller")
client = docker.from_env()


class NewStack(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)

    template: str
    stack_name: str
    domain: str | None = None
    account_id: str | None = None
    cpus: str | None = None
    ram: str | None = None


class FileText(BaseModel):
    path: str = "index.html"
    content: str


# ===== HELPERS =====

def clean_stack_name(raw):
    name = raw.strip().lower().replace("_", "-").replace(" ", "-")
    if not STACK_NAME_RE.fullmatch(name):
        raise HTTPException(400, "Invalid stack name. Use a-z, 0-9 and '-', max 30 characters.")
    return name


def stack_dir(stack):
    return os.path.join(DATA_ROOT, clean_stack_name(stack))


def safe_path(stack, relative_path=""):
    """Return (stack folder, target) for a path sent by the user.
    A path that leaves the folder (../, absolute, symlink) gets a 400."""
    root = os.path.realpath(stack_dir(stack))
    if not os.path.isdir(root):
        raise HTTPException(404, "This stack has no folder yet.")
    target = os.path.realpath(os.path.join(root, relative_path.lstrip("/\\")))
    if os.path.commonpath([root, target]) != root:
        raise HTTPException(400, "Path is outside this stack's folder.")
    return root, target


def writable_path(stack, relative_path):
    """safe_path for a file to write. Creates the parent folders."""
    root, target = safe_path(stack, relative_path)
    if target == root or os.path.isdir(target):
        raise HTTPException(400, "Path must be a file, not a folder.")
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
    except (FileExistsError, NotADirectoryError):
        raise HTTPException(400, "Part of this path is a file, not a folder.")
    return root, target


def secure_filename(name):
    """Keep only the last part of an uploaded name, and only safe characters."""
    name = os.path.basename((name or "").replace("\\", "/"))
    return re.sub(r"[^A-Za-z0-9._-]", "_", name).strip("._")


def list_templates():
    """_base.yml is the part all templates share, so it is not listed."""
    return sorted(f[:-4] for f in os.listdir(TEMPLATE_DIR)
                  if f.endswith(".yml") and not f.startswith("_"))


def docker_cli(*args, **env):
    """The arguments go as a list, never through a shell, so user input
    cannot run as a command."""
    return subprocess.run(["docker", *args], env={**os.environ, **env},
                          capture_output=True, text=True, timeout=120)


# ===== SECURITY AND ERRORS =====

@app.middleware("http")
async def check_api_key(request: Request, call_next):
    sent = request.headers.get("X-API-Key", "")
    # Constant-time compare, so response times do not leak the key.
    if not hmac.compare_digest(sent.encode(), API_KEY.encode()):
        return JSONResponse({"error": "Missing or wrong API key."}, 401)
    return await call_next(request)

#i had some help from claude code for this section, it is used to handle errors and exceptions that may occur during the execution of the application. It provides a way to return appropriate error responses to the client when certain exceptions are raised.
@app.exception_handler(HTTPException)
def http_error(request, err):
    return JSONResponse({"error": err.detail}, err.status_code)


@app.exception_handler(RequestValidationError)
def invalid_request(request, err):
    problem = err.errors()[0]
    return JSONResponse({"error": f"Invalid {problem['loc'][-1]}: {problem['msg']}"}, 400)


@app.exception_handler(DockerException)
def docker_error(request, err):
    code = 404 if isinstance(err, NotFound) else 502
    return JSONResponse({"error": f"Docker error: {getattr(err, 'explanation', None) or err}"}, code)


@app.exception_handler(Exception)
def server_error(request, err):
    return JSONResponse({"error": "Internal server error."}, 500)


# ===== INFO =====

@app.get("/health")
def health():
    client.ping()
    return {"status": "ok"}


@app.get("/templates")
def templates():
    return {"templates": list_templates()}


@app.get("/services")
def services():
    result = []
    for service in client.services.list():
        spec = service.attrs["Spec"]
        labels = spec.get("Labels", {})
        replicated = spec.get("Mode", {}).get("Replicated")
        result.append({
            "id": service.short_id,
            "name": service.name,
            "stack": labels.get(STACK_LABEL, "standalone"),
            "account": labels.get("owner.account", "unassigned"),
            "image": spec["TaskTemplate"]["ContainerSpec"]["Image"].split("@")[0],
            "replicas": replicated.get("Replicas", 0) if replicated else "global",
        })
    return {"services": result}


# ===== STACKS =====

@app.post("/stacks", status_code=201)
def create_stack(new: NewStack):
    # Only names from the templates folder, so the name is safe in a file path.
    if new.template not in list_templates():
        raise HTTPException(404, "Unknown template.")

    stack = clean_stack_name(new.stack_name)
    domain = (new.domain or f"{stack}.{DEFAULT_DOMAIN}").strip().lower()
    account = new.account_id or "unassigned"
    cpus = new.cpus or "0.50"
    ram = (new.ram or "512M").upper()

    if not DOMAIN_RE.fullmatch(domain):
        raise HTTPException(400, "Invalid domain.")
    if not ACCOUNT_RE.fullmatch(account):
        raise HTTPException(400, "Invalid account_id.")
    if not CPUS_RE.fullmatch(cpus) or float(cpus) == 0 or not RAM_RE.fullmatch(ram):
        raise HTTPException(400, "cpus must look like 0.5 and ram like 512M or 1G.")

    # "docker stack deploy" on a name that exists replaces that site without
    # a warning, and the site can belong to a different account.
    if client.services.list(filters={"label": f"{STACK_LABEL}={stack}"}):
        raise HTTPException(409, "A stack with this name already exists.")

    data_path = stack_dir(stack)
    os.makedirs(data_path, exist_ok=True)

    # Docker merges _base.yml with the template and fills their ${VAR}
    # placeholders from the keyword arguments. Swarm has no pull_policy key;
    # --resolve-image always does the same job.
    result = docker_cli(
        "stack", "deploy",
        "--compose-file", os.path.join(TEMPLATE_DIR, "_base.yml"),
        "--compose-file", os.path.join(TEMPLATE_DIR, new.template + ".yml"),
        "--resolve-image", "always",
        "--detach=true",
        stack,
        STACK_NAME=stack, DOMAIN_NAME=domain, ACCOUNT_ID=account,
        MAX_CPUS=cpus, MAX_RAM=ram, DATA_PATH=data_path,
    )
    if result.returncode != 0:
        return JSONResponse({"error": "Deploy failed", "details": result.stderr.strip()}, 500)

    return {"message": "Stack deployed", "stack": stack, "domain": domain,
            "template": new.template, "data_path": data_path}


@app.delete("/stacks/{stack}")
def remove_stack(stack: str, delete_files: bool = False):
    """The site's files stay unless ?delete_files=true is sent."""
    stack = clean_stack_name(stack)
    result = docker_cli("stack", "rm", stack)
    if result.returncode != 0:
        return JSONResponse({"error": "Remove failed", "details": result.stderr.strip()}, 500)

    folder = stack_dir(stack)
    delete_files = delete_files and os.path.isdir(folder)
    if delete_files:
        shutil.rmtree(folder)
    return {"message": "Stack removed", "stack": stack, "files_deleted": delete_files}


# ===== SERVICES =====

@app.get("/services/{service_id}/logs")
def service_logs(service_id: str, lines: int = 100):
    service = client.services.get(service_id)
    chunks = service.logs(stdout=True, stderr=True, timestamps=True,
                          tail=min(max(lines, 1), 1000))
    return {"service": service.name, "logs": b"".join(chunks).decode("utf-8", errors="replace")}


@app.post("/services/{service_id}/{action}")
def service_action(service_id: str, action: Literal["start", "stop", "restart"]):
    service = client.services.get(service_id)
    if action == "stop":
        service.scale(0)
    elif action == "start":
        service.scale(1)
    else:
        service.force_update()
    return {"message": f"{action} sent", "service": service.name}


# ===== FILES =====

@app.get("/files/{stack}")
def list_files(stack: str):
    root, _ = safe_path(stack)
    files = []
    for folder, dirs, names in os.walk(root):
        files += [os.path.relpath(os.path.join(folder, d), root) + "/" for d in dirs]
        files += [os.path.relpath(os.path.join(folder, n), root) for n in names]
    return {"stack": os.path.basename(root), "files": sorted(files)}


@app.post("/files/{stack}/upload", status_code=201)
def upload_file(stack: str, file: UploadFile, path: str = ""):
    filename = secure_filename(file.filename)
    if not filename:
        raise HTTPException(400, "The uploaded file needs a name.")
    if file.size > MAX_UPLOAD:
        raise HTTPException(413, "The file is larger than 50 MB.")
    root, target = writable_path(stack, os.path.join(path, filename))
    with open(target, "wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"message": "Uploaded", "file": os.path.relpath(target, root)}


@app.get("/files/{stack}/edit")
def read_file(stack: str, path: str = "index.html"):
    root, target = safe_path(stack, path)
    if not os.path.isfile(target):
        raise HTTPException(404, "File not found.")
    with open(target, encoding="utf-8", errors="replace") as f:
        return {"path": os.path.relpath(target, root), "content": f.read()}


@app.post("/files/{stack}/edit")
def save_file(stack: str, text: FileText):
    root, target = writable_path(stack, text.path)
    with open(target, "w", encoding="utf-8") as f:
        f.write(text.content)
    return {"message": "Saved", "path": os.path.relpath(target, root)}


if __name__ == "__main__":
    # Development server only. The Dockerfile starts uvicorn with two workers.
    uvicorn.run(app, host="127.0.0.1", port=5000)
