# Docker CLI, Compose and Buildx talk to the VM's existing Docker Engine.
FROM docker:29-cli@sha256:f65e9c50deb9606383e317aabf6ea5336a5e81721ff038de7ec988b998a6336c AS docker_tools
FROM python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90

COPY --from=docker_tools /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker_tools /usr/local/libexec/docker/cli-plugins/ /usr/local/libexec/docker/cli-plugins/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DOCKER_HOST=unix:///var/run/docker.sock \
    UCS_DOCKER_DATA_DIR=/var/lib/ucs-container-backend-docker \
    UCS_STATE_DIR=/var/lib/ucs-container-backend-docker/state

WORKDIR /opt/ucs-controller
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && docker --version && docker compose version && docker buildx version

COPY manage.py client.py ./
COPY hosting/ ./hosting/
COPY templates/ ./templates/
COPY edge/ ./edge/
COPY starters/ ./starters/
COPY --chmod=755 docker/entrypoint.sh /usr/local/bin/ucs-entrypoint

# The entrypoint copies the packaged source here, into the host bind mount.
# Runtime-generated sibling containers need these same absolute host paths.
WORKDIR /var/lib/ucs-container-backend-docker/app
ENTRYPOINT ["ucs-entrypoint"]
CMD ["serve"]
