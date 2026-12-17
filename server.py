"""HTTP transport for the tool service."""
import json
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from service import Service, now

service = Service()


class Handler(BaseHTTPRequestHandler):
    def date_time_string(self, timestamp=None):
        return format_datetime(now(service.data))

    def log_message(self, format, *args):
        pass

    def send_json(self, value):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/tools':
            self.send_json(service.tools())
        else:
            self.send_json({'ok': False, 'error': {'code': 'not_found', 'message': 'Endpoint not found.'}})

    def do_POST(self):
        if self.path == '/reset':
            self.send_json(service.reset())
            return
        if not self.path.startswith('/tools/'):
            self.send_json({'ok': False, 'error': {'code': 'not_found', 'message': 'Endpoint not found.'}})
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size < 0 or size > 65536:
                raise ValueError()
            request = json.loads(self.rfile.read(size))
        except (ValueError, UnicodeDecodeError):
            self.send_json({'ok': False, 'error': {'code': 'invalid_request', 'message': 'Invalid JSON or request size.'}})
            return
        self.send_json(service.call(self.path[len('/tools/'):], request))


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 8000), Handler).serve_forever()
