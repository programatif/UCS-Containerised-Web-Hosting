"""Call the local controller from Terminal without printing the API key."""
import argparse
import json
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from hosting.config import Config


class NoRedirect(HTTPRedirectHandler):
    # The controller's bearer token is valid only at its configured local origin.
    def redirect_request(self, *args):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", choices=["GET", "POST", "PUT", "PATCH", "DELETE"])
    parser.add_argument("path", help="Controller endpoint beginning with /api/")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--json", metavar="OBJECT", help="JSON request body")
    inputs.add_argument("--file", type=Path, help="Upload a file or a project ZIP")
    parser.add_argument("--if-match", metavar="REVISION", help="Check the revision before writing a file")
    parser.add_argument("--output", type=Path, help="Save the response, including binary files")
    args = parser.parse_args()
    cfg = Config.from_env()
    parts = urlsplit(args.path)
    if parts.scheme or parts.netloc or not parts.path.startswith("/api/") or parts.fragment or parts.query:
        parser.error("Supply a local /api/ path.")
    target = f"http://127.0.0.1:{cfg.api_port}" + quote(parts.path, safe="/")
    headers = {"Authorization": "Bearer " + cfg.read_key().decode()}
    data = None
    if args.json is not None:
        data = json.dumps(json.loads(args.json), allow_nan=False).encode()
        headers["Content-Type"] = "application/json"
    elif args.file is not None:
        limit = 16 * 1024 * 1024 if parts.path.endswith("/archive") else 12 * 1024 * 1024
        with args.file.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            parser.error("This file is larger than the upload limit.")
        headers["Content-Type"] = "application/zip" if parts.path.endswith("/archive") else "application/octet-stream"
    if args.if_match:
        headers["If-Match"] = '"' + args.if_match.strip('"') + '"'
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(Request(target, data=data, headers=headers, method=args.method), timeout=180) as result:
            payload = result.read()
            if args.output:
                args.output.write_bytes(payload)
            elif result.headers.get_content_type() == "application/json":
                print(json.dumps(json.loads(payload), indent=2))
            elif payload:
                sys.stdout.buffer.write(payload)
            else:
                print(f"HTTP {result.status}")
    except HTTPError as exc:
        try:
            message = json.loads(exc.read(16384))["error"]
        except (ValueError, KeyError, TypeError):
            message = exc.reason
        sys.exit(f"HTTP {exc.code}: {message}")
    except URLError as exc:
        sys.exit(f"Cannot reach the local controller: {exc.reason}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
