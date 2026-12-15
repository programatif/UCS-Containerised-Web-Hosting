# UCS Container Controller

The controller is a small FastAPI app. It runs on the manager VM of a Docker Swarm.

A hosting website sends requests to the controller. The controller then creates, controls, or removes customer sites in the swarm. Each site is one Docker stack. Traefik sends each domain to the correct site.

This file tells you how to install the controller, how to test it, and how to use the API. `UCS-Controller-Guide.docx` explains the code and gives the full procedure for a new VM.

## Files

| File | Function |
|---|---|
| `app.py` | The controller |
| `templates/_base.yml` | The part that all templates share |
| `templates/*.yml` | One template for each type of site: static, php, python, node, csharp |
| `Dockerfile` | Builds the controller image |
| `requirements.txt` | The Python libraries |

## Before you start

You must have these items:

- An Ubuntu VM with Docker Engine. Install Docker from the official repository: https://docs.docker.com/engine/install/ubuntu/
- The `UCS-CONTAINER` folder on the VM.
- A user that can run `docker` without `sudo`.

## 1. Prepare the VM

Do these steps one time.

1. Make the VM a swarm manager. Replace `<VM_IP>` with the IP address of the VM.

   ```bash
   docker swarm init --advertise-addr <VM_IP>
   ```

2. Create the network that Traefik and all sites use.

   ```bash
   docker network create --driver overlay --attachable traefik-public
   ```

3. Create the folder for the site files.

   ```bash
   sudo mkdir -p /var/lib/docker-stacks
   ```

4. Start Traefik. Traefik listens on port 80.

   ```bash
   docker service create --name traefik \
     --constraint node.role==manager \
     --publish 80:80 \
     --network traefik-public \
     --mount type=bind,source=/var/run/docker.sock,target=/var/run/docker.sock,readonly \
     traefik:v3.6 \
     --providers.swarm=true \
     --providers.swarm.exposedbydefault=false \
     --entrypoints.web.address=:80
   ```

## 2. Start the controller

1. Go to the `UCS-CONTAINER` folder.

2. Build the image.

   ```bash
   docker build -t ucs-controller:1.0 .
   ```

3. Create the API key. Do this step one time only. The commands save the key in `~/ucs.env`.

   ```bash
   echo "export CONTROLLER_API_KEY=$(openssl rand -hex 32)" > ~/ucs.env
   chmod 600 ~/ucs.env
   source ~/ucs.env
   ```

4. Start the container.

   ```bash
   docker run -d --name ucs-controller --restart unless-stopped \
     -p 127.0.0.1:5000:5000 \
     -e CONTROLLER_API_KEY \
     -v /var/run/docker.sock:/var/run/docker.sock \
     -v /var/lib/docker-stacks:/var/lib/docker-stacks \
     -v "$PWD/templates:/app/templates:ro" \
     ucs-controller:1.0
   ```

The options of the `docker run` command have these functions:

| Option | Function |
|---|---|
| `-p 127.0.0.1:5000:5000` | Makes the API available on the VM only |
| `-e CONTROLLER_API_KEY` | Gives the key from your shell to the container |
| `-v /var/run/docker.sock:...` | Lets the controller control Docker |
| `-v /var/lib/docker-stacks:...` | Gives the controller the folder for the site files |
| `-v "$PWD/templates:..."` | Lets you change a template without a new build |

**CAUTION:** Do not open port 5000 to the internet. The controller has root access to the VM through `docker.sock`. Only the hosting website must have access to the API.

**NOTE:** The `/var/lib/docker-stacks` path must be the same on the two sides of the `-v` option. The controller sends this path to Swarm, and Swarm reads it on the VM.

### Run the controller without a container

Use this procedure for tests only.

1. Create a Python environment and install the libraries.

   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

2. Make your user the owner of the data folder.

   ```bash
   sudo chown $USER /var/lib/docker-stacks
   ```

3. Load the key and start the controller. It listens on `127.0.0.1:5000`.

   ```bash
   source ~/ucs.env
   python app.py
   ```

## 3. Test the controller

1. Put the two headers into variables.

   ```bash
   K="X-API-Key: $CONTROLLER_API_KEY"
   J="Content-Type: application/json"
   ```

2. Get the list of templates.

   ```bash
   curl -H "$K" localhost:5000/templates
   ```

3. Create a static site with the name `demo`.

   ```bash
   curl -H "$K" -H "$J" -d '{"template":"static","stack_name":"demo","account_id":"42"}' localhost:5000/stacks
   ```

4. Put a page into the site.

   ```bash
   curl -H "$K" -H "$J" -d '{"path":"index.html","content":"<h1>Hello</h1>"}' localhost:5000/files/demo/edit
   ```

5. Open the site through Traefik. The response must show the page.

   ```bash
   curl -H "Host: demo.harrys-cv.me" localhost
   ```

6. Remove the site and its files.

   ```bash
   curl -H "$K" -X DELETE "localhost:5000/stacks/demo?delete_files=true"
   ```

## Settings

The controller reads its settings from environment variables.

| Variable | Default | Function |
|---|---|---|
| `CONTROLLER_API_KEY` | None | The API key. It must have 16 characters or more. The controller does not start without it |
| `DATA_ROOT` | `/var/lib/docker-stacks` | The folder that contains one folder for each stack |
| `DEFAULT_DOMAIN` | `harrys-cv.me` | If a request has no domain, the site gets `<stack_name>.<DEFAULT_DOMAIN>` |

## API

Each request must have the header `X-API-Key: <key>`. If there is an error, the response is JSON: `{"error": "..."}`.

| Method | Route | Function |
|---|---|---|
| GET | `/health` | Makes sure that Docker answers |
| GET | `/templates` | Lists the template names |
| GET | `/services` | Lists the services with stack, account, image, and replicas |
| POST | `/stacks` | Creates a site from a template |
| DELETE | `/stacks/<stack>` | Removes a site. Add `?delete_files=true` to delete its files too |
| GET | `/services/<id>/logs?lines=100` | Gives the last log lines. The maximum is 1000 |
| POST | `/services/<id>/start` | Sets the service to 1 replica |
| POST | `/services/<id>/stop` | Sets the service to 0 replicas |
| POST | `/services/<id>/restart` | Replaces the containers one at a time |
| GET | `/files/<stack>` | Lists the files of a site |
| POST | `/files/<stack>/upload?path=sub` | Uploads a file in the form field `file`. The maximum is 50 MB |
| GET | `/files/<stack>/edit?path=index.html` | Reads a text file |
| POST | `/files/<stack>/edit` | Saves a text file. JSON: `path`, `content` |

### Fields of `POST /stacks`

| Field | Necessary | Default | Rule |
|---|---|---|---|
| `template` | Yes | | A name from `GET /templates` |
| `stack_name` | Yes | | `a-z`, `0-9`, and `-`. The maximum is 30 characters |
| `domain` | No | `<stack_name>.<DEFAULT_DOMAIN>` | A valid domain name |
| `account_id` | No | `unassigned` | The owner of the site |
| `cpus` | No | `0.50` | A number more than 0, for example `0.5` |
| `ram` | No | `512M` | A number with `M` or `G`, for example `256M` or `1G` |

If a stack with the same name exists, the response is a 409 error. Remove that stack first, or use a different name.

A file path cannot go out of the folder of its stack. A path that tries gets a 400 error.

## Templates

| Template | Image | Put these files in the stack folder |
|---|---|---|
| static | nginx:1.27-alpine | `index.html` and its other files |
| php | php:8.3-apache | `index.php` |
| python | python:3.12-slim | `app.py` with an object named `app`, and `requirements.txt` with gunicorn |
| node | node:22-alpine | `server.js` that listens on port 3000 |
| csharp | mcr.microsoft.com/dotnet/aspnet:8.0 | The output of `dotnet publish`. The main file must be `app.dll` |

`templates/_base.yml` contains the parts that all templates share. These are the network, the CPU and RAM limits, the restart policy, and the Traefik labels. A template contains only its image, start command, folder mount, and port.

The controller gives the two files to `docker stack deploy`, and Docker merges them. The controller also sets these values for the `${...}` placeholders: `STACK_NAME`, `DOMAIN_NAME`, `ACCOUNT_ID`, `MAX_CPUS`, `MAX_RAM`, and `DATA_PATH`.

### Add a template

1. Copy one of the template files in `templates/`. Give the copy a new name.
2. Change the image, the start command, the folder mount, and the port.

The controller reads the `templates` folder at each request. Thus the new template is in `GET /templates` immediately.

### Two Swarm rules that the project obeys

- `docker stack deploy` does not accept the Compose `pull_policy` key. The controller uses `--resolve-image always` as an alternative. Swarm then looks in the registry for the image tag at each deploy.
- Docker replaces `${...}` in values only, not in the names of keys. Thus the labels in `_base.yml` are a list of `key=value` items. If the labels were keys, all sites would get the same Traefik router name.
