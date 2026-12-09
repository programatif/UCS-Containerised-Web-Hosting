"""A small WSGI app. Gunicorn calls application for each request."""
from datetime import datetime, timezone


def application(environ, start_response):
    message = f"Hello from UCS Python at {datetime.now(timezone.utc):%H:%M:%S} UTC"
    body = message.encode()
    start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
    return [body]
