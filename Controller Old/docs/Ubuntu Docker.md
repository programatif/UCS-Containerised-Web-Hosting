# Run the backend on an Ubuntu VM with Docker

Copy this entire project folder to your Ubuntu VM. The `Dockerfile` packages Python, the backend dependencies, the Docker CLI, Compose and Buildx. You do not need to install Python or create a virtual environment on the VM.

The VM needs a running Docker Engine 28 or later and Docker Compose 2.30 or later. Use the [official Ubuntu installation instructions](https://docs.docker.com/engine/install/ubuntu/) if they are not installed. The commands below assume your account can run Docker; use `sudo docker` if your VM requires it.

## Start

Open Terminal **inside this project folder** and run:

```sh
docker compose up -d --build
```

This builds and starts the controller. On first startup it generates a private API key, prepares the approved hosting images and starts the site proxy. Image downloads can take several minutes.

Check startup progress:

```sh
docker compose logs -f backend
```

Look for `Backend API: http://127.0.0.1:5060/api`. Control-C exits the log viewer; the service continues in the background. Check the API from the VM:

```sh
curl --noproxy '*' http://127.0.0.1:5060/health
```

Expected response: `{"status":"ok"}`. `docker compose ps` also shows the controller's health. This health check reports API liveness.

## Create your first website

Run these commands one at a time from the project folder:

```sh
docker compose exec backend python client.py POST /api/users --json '{"user_id":"demo-student"}'
```

```sh
docker compose exec backend python client.py POST /api/users/demo-student/containers --json '{"container_id":"demo-site","stack":"static"}'
```

Open the exact `url` returned, using a browser on the VM. A repeated creation of the same container returns 409; use GET to inspect an existing demo:

```sh
docker compose exec backend python client.py GET /api/users/demo-student/containers/demo-site
```

Stop a site while keeping its files:

```sh
docker compose exec backend python client.py POST /api/users/demo-student/containers/demo-site/stop
```

Start it again:

```sh
docker compose exec backend python client.py POST /api/users/demo-student/containers/demo-site/start
```

For an upload, first copy the local file into the controller. These commands assume `homepage.html` exists in your current VM directory:

```sh
docker compose cp ./homepage.html backend:/tmp/homepage.html
```

```sh
docker compose exec backend python client.py PUT /api/users/demo-student/containers/demo-site/files/public/index.html --file /tmp/homepage.html
```

Other API operations in the main README work with the same prefix: replace `.venv/bin/python` with `docker compose exec backend python`.

## Persistent storage and Docker access

The default host storage directory is `/var/lib/ucs-container-backend-docker`:

```text
app/                 packaged source and approved web-server configurations
state/api.key        private management credential
state/users/         student projects, records and website files
state/routes/        generated proxy routes
state/locks/         locks for project operations
```

The startup script copies the image's application into `app/` while retaining `state/`. Rebuilding or replacing the controller retains the API key and student files. This is a separate installation from the original `sh start.sh` setup; existing projects are not automatically migrated. Back up the state while project writes are stopped, and keep the same absolute storage path when restoring the installation.

The data directory is mounted at the **same absolute path** on the VM and inside the controller. This matters because [Docker bind mounts are resolved on the daemon's host](https://docs.docker.com/engine/storage/bind-mounts/). Student containers also need the generated file and configuration paths to exist there. Keep the source and target paths identical if you customize Compose.

The controller uses the VM's Docker socket to create sibling containers; it does not run another Docker daemon. It runs as root and its socket access gives it administrative control of the VM's Docker engine. Operate it as a trusted backend. Student containers retain the existing restricted settings and do not receive this socket.

## Ports and access from your laptop

The default API is `127.0.0.1:5060` and the site proxy is `127.0.0.1:8090` **on the VM**. Linux [host networking](https://docs.docker.com/engine/network/drivers/host/) lets the packaged controller retain these local bindings. This Compose setup targets Linux; Docker Desktop requires its optional host-networking feature for equivalent host access.

For an SSH-only VM, open a separate terminal on your laptop and create a tunnel, replacing `your-user@your-vm` with your actual SSH destination:

```sh
ssh -N -L 15060:127.0.0.1:5060 -L 18090:127.0.0.1:8090 your-user@your-vm
```

Keep that SSH connection open. Visit `http://127.0.0.1:15060/health` on the laptop. For a returned site URL, retain its generated `.localhost` hostname but change the port from `8090` to `18090` in the laptop's browser. The hostname selects the correct website. These laptop ports avoid the original local backend's default ports.

Setting a university domain does not configure public networking by itself. Shared public access still needs wildcard DNS and HTTPS ingress that preserves the Host header.

If VM ports 5060 or 8090 are already occupied, create a `.env` beside `compose.yaml` before the first start:

```dotenv
UCS_API_PORT=15060
UCS_EDGE_PORT=18090
```

Use the selected VM ports in your checks and the right-hand side of SSH forwarding rules. Optional settings are `UCS_SITE_DOMAIN`, `UCS_MAX_CONTAINERS` and `UCS_DOCKER_DATA_DIR` (a dedicated absolute host path). Keep the same `.env` for subsequent commands. Changing the data path selects a different installation, not a migration. The API key is generated privately in state; do not put it in `.env` or source control.

## Restart, update and stop

Restart the controller:

```sh
docker compose restart backend
```

After copying updated project code to the VM, rebuild and recreate it:

```sh
docker compose up -d --build
```

Stop/remove only the controller:

```sh
docker compose down
```

The proxy and student containers are created by the controller as separate Compose projects, so `docker compose down` does not stop them. Stop student sites using their API `/stop` operations first if you want them stopped. To stop the proxy too, run this before taking the controller down:

```sh
docker compose exec backend python manage.py edge-stop
```

Restarting the controller starts its proxy again. It does not automatically start student sites you explicitly stopped. Persistent storage is retained by all the commands above.

## Verification on 9 December 2026

The image built successfully for Linux ARM64 and AMD64. The existing test suite ran inside the ARM64 Linux controller container with Docker integration enabled: **51 passed, none skipped**, covering all four hosted stacks. The AMD64 image also passed its Python import check. The packaged Docker CLI/Buildx built the approved Python workload image successfully.

A separate deployment check exercised the Compose entrypoint, API authentication, website creation and file upload. Recreating the controller retained the API key, website URL, active file revision and uploaded contents; stopping and starting the site also passed. The two pre-existing Docker containers kept their original IDs, start times and restart counts. This was tested locally through Docker Desktop's Linux engine; the user's Ubuntu VM was not accessed.
