from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from store.payments.charge import charge_status


class Storefront(SimpleHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/checkout":
            self.send_error(404)
            return
        status = charge_status(100)
        self.send_response(200 if status == "accepted" else 422)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(status.encode())


if __name__ == "__main__":
    assets = Path(__file__).resolve().parent / "static"
    handler = partial(Storefront, directory=assets)
    with ThreadingHTTPServer(("127.0.0.1", 8000), handler) as server:
        server.serve_forever()
