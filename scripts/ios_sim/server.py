"""docs/ を配り、/log?… を標準出力に1行ずつ書く（scripts/ios_sim/run.sh が読む）。"""

import http.server
import sys
import urllib.parse


class H(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/log":
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items() if k != "t"}
            for k, v in q.items():
                print(f"LOG {k} {v}", flush=True)
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(
        ("127.0.0.1", int(sys.argv[1])), lambda *a: H(*a, directory=sys.argv[2])
    ).serve_forever()
