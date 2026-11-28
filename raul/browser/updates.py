"""Serve only RAUL's signed extension and update manifest on loopback."""

import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def main() -> None:
    directory = Path(sys.argv[1])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            if path not in ("/update.xml", "/extension.crx"):
                self.send_error(404)
                return
            try:
                content = (directory / path[1:]).read_bytes()
            except OSError:
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/xml" if path.endswith(".xml") else "application/x-chrome-extension",
            )
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    HTTPServer(("127.0.0.1", 8766), Handler).serve_forever()


if __name__ == "__main__":
    main()
