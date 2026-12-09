# UCS container backend

This Python service gives the university’s trusted application an HTTP API for Docker containers. Send a student ID to provision a directory. Create a container under that ID, choose a supported stack, and manage its settings and files through the same API. The editable [Backend Implementation Plan](docs/Backend%20Implementation%20Plan.docx) 

## Run in Docker on an Ubuntu VM

With Docker Engine and Docker Compose installed, run `docker compose up -d --build` from this folder. The controller image includes Python and its dependencies. See [Ubuntu Docker setup](docs/Ubuntu%20Docker.md) for startup checks, persistent storage, client commands and accessing the VM from your laptop.

## First run directly on Mac or Linux

Use Python 3.11 or later, Docker Engine 28 or later and Docker Compose 2.30 or later. Docker Desktop provides the engine and Compose on a Mac. The operator must be able to access a local Unix Docker socket.

1. Extract the ZIP and open Docker Desktop. On Linux, start Docker Engine.
2. Open Terminal in the extracted **UCS-Container-Backend** folder. On a Mac you can type `cd` followed by a space, drag the folder into Terminal, then press Return.
3. Run this command and leave the window open.

```sh
sh start.sh
```

The first run installs the locked Python dependencies, creates a private API key, prepares the approved images and starts the proxy and API. Terminal prints `Backend API: http://127.0.0.1:5060/api`. Opening [the health endpoint](http://127.0.0.1:5060/health) returns JSON. This is a controller service operated through HTTP requests.

### Create your first site

Open a **second Terminal in the same extracted folder**. Provision the example student. The terminal client reads the private key locally for each request.

```sh
.venv/bin/python client.py POST /api/users --json '{"user_id":"tif23000460"}'
```

Create a container called `coursework` for that student.

```sh
.venv/bin/python client.py POST /api/users/tif23000460/containers --json '{"container_id":"coursework","stack":"static"}'
```

The response includes `container_id`, `status`, `url`, `compose_file` and `mounted_folder`. Open the **actual `url` from your response**. With the default configuration it opens on the Docker host and displays the starter site. Allow a few seconds for the new route to become visible. The example user and container names above can be replaced with your own IDs. Identical container IDs are supported under different users.



### Change the site from Terminal

The examples below use one variable for the path. Set it in the same second Terminal.

```sh
site=/api/users/tif23000460/containers/coursework
```

| Action | Command |
| --- | --- |
| See status and URL | `.venv/bin/python client.py GET "$site"` |
| Stop the site and retain its files | `.venv/bin/python client.py POST "$site/stop"` |
| Start a stopped site | `.venv/bin/python client.py POST "$site/start"` |
| Restart from its saved Compose configuration | `.venv/bin/python client.py POST "$site/restart"` |
| See the concrete Docker Compose file | `.venv/bin/python client.py GET "$site/compose"` |
| List uploaded filenames and sizes | `.venv/bin/python client.py GET "$site/files"` |
| Download the homepage | `.venv/bin/python client.py GET "$site/files/public/index.html" --output homepage.html` |
| Save the edited homepage | `.venv/bin/python client.py PUT "$site/files/public/index.html" --file homepage.html` |

For an individual upload, take an existing local file and send it to its destination path. This example uploads the supplied HTML starter as a second page. Open the site’s URL followed by `/about.html`. Repeating the same PUT with edited bytes replaces the page.

```sh
.venv/bin/python client.py PUT "$site/files/public/about.html" --file starters/static/public/index.html
```

Update any of the four Compose settings in one request. The API returns the updated site URL and the selected folder. A new mount folder starts with a copy of the current files. Selecting an existing folder restores its last contents.

```sh
.venv/bin/python client.py PATCH "$site/compose" --json '{"subdomain":"final","cpus":0.75,"memory_mb":192,"mount_folder":"submission"}'
```

To remove just the uploaded page from the selected folder, run:

```sh
.venv/bin/python client.py DELETE "$site/files/public/about.html"
```

When you intend to permanently remove the whole example container and its saved files, run:

```sh
.venv/bin/python client.py DELETE "$site"
```

## HTTP contract for the team

Send `Authorization: Bearer <service-token>` from the trusted calling server. Its operator can read the generated token from `UCS_STATE_DIR/api.key`. Keep the token in server-side secret storage. It grants management access across users. The calling application authenticates the student, checks which user ID they may manage and supplies that ID in the request. The ID alone does not grant access. The controller provides project storage on disk and has no dependency on the group database.

The API uses JSON unless noted. In the table, **U** means `/api/users/{user_id}` and **C** means `/api/users/{user_id}/containers/{container_id}`.

| Operation | Method and endpoint | Request or result |
| --- | --- | --- |
| API liveness | `GET /health` | Public local JSON response. |
| Provision user by ID | `POST /api/users` with `{"user_id":"tif23000460"}`, or `PUT U` | 201 for a new directory, 200 if already provisioned. |
| List a user’s containers | `GET U/containers` | Returns `containers` with their status and site URL. |
| Create from Compose | `POST U/containers` | JSON fields `stack`, `container_id` and `settings` are optional. Defaults to a static site and a generated ID. Returns 201 after the container passes its health check. |
| Inspect or delete | `GET C`, `DELETE C` | Inspection returns metadata. Deletion removes the container, route, network and project directory and returns 204. |
| Stop, start or restart | `POST C/stop`, `POST C/start`, `POST C/restart` | Retains project files. Restart runs the service again. Changing its Compose configuration can require Docker to recreate the container. |
| Read or update Compose | `GET C/compose`, `PATCH C/compose` | GET returns YAML. PATCH takes any combination of the settings below and returns project JSON. |
| Browse files | `GET C/files` | Lists regular files by release-relative path and size in bytes. |
| Upload or edit a file | `PUT C/files/{path}` | Send raw bytes. Missing parent folders are created. |
| Read or delete a file | `GET C/files/{path}`, `DELETE C/files/{path}` | GET returns file bytes as an attachment. DELETE returns the updated project. |
| Replace the whole active folder | `PUT C/archive` | Send ZIP bytes with `Content-Type: application/zip`. Validate the full replacement before publishing it. |

For an edit based on a previous read, send the most recent quoted `ETag` in the `If-Match` header. The file and archive endpoints return 412 if another update has changed the active revision. The terminal client accepts the same revision with `--if-match REVISION`. GET never serves uploaded HTML from the API’s management address. Visit the returned site URL to render it.

IDs accept 1–40 ASCII letters, digits and internal hyphens. The API normalises IDs to lowercase. Sending your own stable container ID lets you check with GET if a creation request is interrupted. A duplicate ID under the same user gets 409. Filenames keep their exact case.

| Compose setting | Default | Accepted value and effect |
| --- | --- | --- |
| `subdomain` | Container ID | DNS label of 1–40 letters, digits or internal hyphens. Changes the host rule in the Traefik labels. A stable generated suffix keeps sites distinct. |
| `cpus` | 0.5 | Numeric CPU quota from 0.1 to 4 cores. |
| `memory_mb` | 256 | 64–1024 MiB, as a whole number. |
| `mount_folder` | `site` | One project-local folder name with the same rules as an ID. Picks the source of the read-only site bind mount at `/srv/site`. Up to eight named folders per container. |

The saved `docker-compose.yaml` is generated from the operator’s templates. Make per-container changes with PATCH. A running site is recreated to apply new settings or a file release; a stopped site stays stopped. Each container has its own internal network and CPU/memory limits. Traefik’s file provider reads routes derived from the same host and port labels saved to Compose. The site proxy needs access only to its routes directory. The host keeps its Docker socket private.

## Storage and stack layouts

The default private state is `~/.local/state/ucs-container-backend`. By default the directory for an API-supplied ID and a container has this structure:

```text
users/
  tif23000460/
    coursework/
      docker-compose.yaml
      record.json
      mounts/
        site/
          <revision>/
            public/
              index.html
```

`UCS_USERS_ROOT` sets the parent of the user directories. For example, `UCS_USERS_ROOT=/srv/ucs/users` gives `/srv/ucs/users/tif23000460/coursework/` on the university server. An operator who specifically needs `/usr/tif23000460/coursework/` can set the parent to `/usr` on a host where that account has permission. The API returns paths relative to the chosen root. Its container ID stays the same across Compose configuration changes, even when Docker replaces the underlying process or container. Uploads are staged under the target container and the selected revision is mounted into it. If a live redeployment fails, the controller restores the last recorded configuration and files. Per-user locking prevents two writes from updating the same record at once.

| Stack | Required files at the release or ZIP root |
| --- | --- |
| `static` | `public/index.html` with CSS, JavaScript and images under `public/` |
| `php` | `public/index.php` with PHP 8.4 and Apache |
| `python` | `app.py` with a WSGI callable named `application`, served by Gunicorn |
| `dotnet` | Published .NET 10 files including `App.dll`, `App.deps.json` and `App.runtimeconfig.json` |

The `starters/` directory holds tiny hosted workloads so a new container can start before you upload your files. The editable C# project that builds the .NET starter is in `starter-source/dotnet/`. A ZIP may be up to 16 MiB compressed. A release may contain up to 512 files and folders, 12 MiB per file and 32 MiB in total. Use relative paths such as `public/images/logo.png`. Requests reject links, private keys, hidden project files and uploaded Compose configuration. A running site needs its stack entrypoint. Stop the site first to remove and rebuild that file, then start it again.

## Host settings

Set these on the operator’s host before launching. Use the same settings in both Terminal windows and in subsequent starts.

| Variable | Default | Purpose |
| --- | --- | --- |
| `UCS_STATE_DIR` | `~/.local/state/ucs-container-backend` | Private key, lock files and proxy routing. This directory must be owned by the operator and private (mode 700). |
| `UCS_USERS_ROOT` | `$UCS_STATE_DIR/users` | Parent of the user directories. The operator needs write access. |
| `UCS_API_PORT` | `5060` | Local management API on `127.0.0.1`. |
| `UCS_EDGE_PORT` | `8090` | Local site proxy on `127.0.0.1`. |
| `UCS_SITE_DOMAIN` | `localhost` | Site domain suffix. A university suffix requires wildcard DNS and HTTPS ingress that preserves the Host header. |
| `UCS_MAX_CONTAINERS` | `3` | Maximum active or stopped containers per user, configurable from 1 to 1000. |

The two local ports belong to this backend. A `.localhost` link opens on the machine running Docker. University-wide access and multi-node Swarm deployment are separate infrastructure steps in the group plan. Keep the controller on a trusted server. Use Control-C to stop the API. To stop its local site proxy separately, run `.venv/bin/python manage.py edge-stop`. Use the lifecycle API to stop individual hosted containers.

## Reading the code and checking it

| File | What to look for |
| --- | --- |
| `hosting/api.py` | Bearer authentication, paths, request bodies, ETags and JSON responses. |
| `hosting/store.py` | User/container directories, saved records, settings, rollback and lifecycle operations. |
| `hosting/runtime.py` | Generation and execution of each concrete Compose file, Docker settings and Traefik routes. |
| `templates/docker-compose.yaml`, `templates/*.yml`, `edge/compose.yml` | Shared site template, approved stack profiles and the proxy definition. |
| `hosting/files.py`, `hosting/uploads.py` | Bounded upload, file edit, deletion and validation before a release becomes active. |
| `hosting/config.py`, `manage.py`, `start.sh`, `client.py` | Local configuration, private credential, launch and API calls. |

Install the test runner in the project environment, then run the tests from this folder.

```sh
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest -q
```

The Docker acceptance tests create their own temporary installation and ports. Run them with Docker available and the images prepared:

```sh
UCS_LIVE_TESTS=1 .venv/bin/python -m pytest -q
```

Common API responses are 400 for an invalid setting or project, 401 for an invalid token, 404 for an unknown user/container/file, 409 for an ID or file conflict, 412 for a stale revision, 413 for an oversized upload, and 503 when the host cannot complete a Docker or storage operation.
