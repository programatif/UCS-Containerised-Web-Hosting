"""JSON management API for the university's trusted calling service."""
import hmac
import json
import re
from io import BytesIO

from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import HTTPException

from .config import Config
from .store import Store, fields
from .uploads import MAX_ARCHIVE, MAX_FILE, Problem


def create_app(config, runtime, key):
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=MAX_ARCHIVE, TRUSTED_HOSTS=["127.0.0.1", "localhost", "[::1]"])
    store = Store(config, runtime)
    expected = b"Bearer " + key
    base = "/api/users/<uid>/containers"
    item = base + "/<cid>"

    @app.before_request
    def authenticate():
        if request.endpoint == "health":
            return
        supplied = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(supplied, expected):
            raise Problem(401, "A valid controller API token is required.")

    @app.after_request
    def response_headers(response):
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
                                 "Referrer-Policy": "no-referrer"})
        if response.status_code == 401:
            response.headers["WWW-Authenticate"] = 'Bearer realm="ucs-controller"'
        return response

    @app.errorhandler(Problem)
    def problem(exc):
        return jsonify(error=str(exc)), exc.status

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return jsonify(error=exc.name), exc.code

    @app.errorhandler(OSError)
    @app.errorhandler(RuntimeError)
    def unavailable(exc):
        # Keep host paths and Docker diagnostics out of client responses.
        app.logger.warning("Container operation failed (%s).", type(exc).__name__)
        return jsonify(error="Container service unavailable. Check Docker and the host storage, then check status before retrying."), 503

    def body():
        request.max_content_length = 16 * 1024
        data = request.get_json()
        if not isinstance(data, dict):
            raise Problem(400, "Send a JSON object.")
        return data

    def expected_revision():
        value = request.headers.get("If-Match")
        if value is None:
            return None
        if not re.fullmatch(r'"[a-f0-9]{16}"', value):
            raise Problem(400, 'Use the most recent quoted ETag in If-Match.')
        return value[1:-1]

    def with_revision(data):
        response = jsonify(data)
        response.set_etag(data["revision"])
        return response

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.post("/api/users")
    def provision_json():
        data = body()
        fields(data, ("user_id",))
        with store.locked(data.get("user_id")) as uid:
            data, status = store.add_user(uid)
            return jsonify(data), status

    @app.put("/api/users/<uid>")
    def provision(uid):
        with store.locked(uid) as uid:
            data, status = store.add_user(uid)
            return jsonify(data), status

    @app.get(base)
    def containers(uid):
        with store.locked(uid) as uid:
            return jsonify(containers=[store.view(rec) for rec in store.records(uid)])

    @app.post(base)
    def create(uid):
        data = body()
        with store.locked(uid) as uid:
            result = store.create(uid, data)
        response = with_revision(result)
        response.status_code = 201
        response.headers["Location"] = f"/api/users/{uid}/containers/{result['container_id']}"
        return response

    @app.get(item)
    def details(uid, cid):
        with store.locked(uid) as uid:
            _, record = store.load(uid, cid)
            return with_revision(store.view(record))

    @app.delete(item)
    def remove(uid, cid):
        with store.locked(uid) as uid:
            store.lifecycle(uid, cid, "delete")
        return "", 204

    @app.post(item + "/start", defaults={"action": "start"})
    @app.post(item + "/stop", defaults={"action": "stop"})
    @app.post(item + "/restart", defaults={"action": "restart"})
    def lifecycle(uid, cid, action):
        with store.locked(uid) as uid:
            return with_revision(store.lifecycle(uid, cid, action))

    @app.get(item + "/compose")
    def compose(uid, cid):
        with store.locked(uid) as uid:
            directory, _ = store.load(uid, cid)
            return Response((directory / "docker-compose.yaml").read_bytes(), mimetype="application/yaml")

    @app.patch(item + "/compose")
    def configure(uid, cid):
        data = body()
        with store.locked(uid) as uid:
            return with_revision(store.configure(uid, cid, data))

    @app.get(item + "/files")
    def listing(uid, cid):
        with store.locked(uid) as uid:
            return with_revision(store.files(uid, cid))

    @app.route(item + "/files/<path:filename>", methods=["GET", "PUT", "DELETE"])
    def file(uid, cid, filename):
        request.max_content_length = MAX_FILE
        if request.method in ("GET", "HEAD"):
            with store.locked(uid) as uid:
                raw, revision = store.files(uid, cid, filename)
            result = Response(raw, mimetype="application/octet-stream")
            result.headers["Content-Disposition"] = "attachment"
            result.set_etag(revision)
            return result
        raw = request.get_data(cache=False) if request.method == "PUT" else None
        revision = expected_revision()
        with store.locked(uid) as uid:
            return with_revision(store.update_files(uid, cid, path=filename, data=raw, expected=revision))

    @app.put(item + "/archive")
    def archive(uid, cid):
        if request.mimetype != "application/zip":
            raise Problem(415, "Send the project ZIP as application/zip.")
        stream = BytesIO(request.get_data(cache=False))
        revision = expected_revision()
        with store.locked(uid) as uid:
            return with_revision(store.update_files(uid, cid, archive=stream, expected=revision))

    return app


def from_env():
    from .runtime import Runtime
    config = Config.from_env()
    return create_app(config, Runtime(config.state, config.edge_port), config.read_key())
