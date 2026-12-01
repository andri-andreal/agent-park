#!/usr/bin/env python3
"""Serve the pixel-art office view of Agent Park on http://127.0.0.1:8787.

Uses the same monitors as the terminal screensaver (via park_state.State) and
only listens on localhost. Standard library only.

Usage: python3 office2d/serve.py [--port 8787] [--open]
"""
import argparse
import json
import os
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from park_state import State  # noqa: E402
from screensaver import AGENT_POLL  # noqa: E402

latest = {'body': b'null', 'seq': 0}
monsters = []
lock = threading.Lock()


def poll_forever():
    state = State()
    while True:
        try:
            snapshot = state.poll(time.time())
            with lock:
                # Each monster is announced once; keep it until the view fetched it.
                monsters.extend(snapshot['monsters'])
                snapshot['monsters'] = list(monsters)
                latest['body'] = json.dumps(snapshot).encode()
                latest['seq'] += 1
                monsters.clear()
        except Exception as error:  # keep serving the last good state
            print('poll failed:', error, file=sys.stderr)
        time.sleep(AGENT_POLL)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/state':
            with lock:
                body, seq = latest['body'], latest['seq']
            self.send(200, body, 'application/json', {'X-Seq': str(seq)})
        elif path in ('/', '/index.html'):
            with open(os.path.join(HERE, 'index.html'), 'rb') as handle:
                self.send(200, handle.read(), 'text/html; charset=utf-8')
        else:
            self.send(404, b'not found', 'text/plain')

    def send(self, code, body, kind, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main(argv=sys.argv[1:]):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--open', action='store_true', help='open the browser')
    args = parser.parse_args(argv)
    threading.Thread(target=poll_forever, daemon=True).start()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    url = f'http://127.0.0.1:{args.port}/'
    print('Agent Park office:', url, '(add ?demo for sample agents)')
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
