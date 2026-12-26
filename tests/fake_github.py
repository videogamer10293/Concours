"""Stands in for GitHub in the checks of the packages: python tests/fake_github.py <folder with the packages of a version> <port>"""

import hashlib
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def release(packages: list[Path]) -> dict:
    version = re.search(r"-(\d+\.\d+\.\d+)-", packages[0].name)[1]
    return {"tag_name": f"v{version}", "assets": [
        {"name": one.name, "size": one.stat().st_size, "digest": f"sha256:{hashlib.sha256(one.read_bytes()).hexdigest()}"} for one in packages]}


def server(folder: Path, port: int = 0) -> ThreadingHTTPServer:
    packages = sorted(folder.glob("concours-*"))

    class GitHub(BaseHTTPRequestHandler):
        def do_GET(self):
            package = next((one for one in packages if self.path.endswith(f"/releases/download/{about['tag_name']}/{one.name}")), None)
            data = json.dumps(about).encode() if self.path.endswith("/releases/latest") else package.read_bytes() if package else b""
            self.send_response(200 if data else 404)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    about = release(packages)
    return ThreadingHTTPServer(("127.0.0.1", port), GitHub)


if __name__ == "__main__":
    server(Path(sys.argv[1]), int(sys.argv[2])).serve_forever()
