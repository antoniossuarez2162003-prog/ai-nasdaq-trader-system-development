"""Local-only static file server for dashboards. Binds to 127.0.0.1; serves files, accepts no input."""
from __future__ import annotations

import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class _ReadOnlyHandler(SimpleHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        self.send_error(405)

    do_PUT = do_DELETE = do_PATCH = do_POST


def serve(directory: str, port: int = 8765) -> None:
    handler = functools.partial(_ReadOnlyHandler, directory=directory)
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Dashboard (read-only, local only): http://127.0.0.1:{port}/")
        httpd.serve_forever()
