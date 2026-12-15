"""Provider connection held outside the native containers; the credential never enters a container or its tools.

  DEEPSEEK_API_KEY=... python3 runner/native/provider_relay.py <socket path>      # path: $NATIVE_ROOT/private/provider.sock
  PM_PROVIDER_ENV_FILE=<file>  python3 runner/native/provider_relay.py <socket>   # alternative: a mode 600 file with DEEPSEEK_API_KEY=...

The relay forwards only POST /v1/chat/completions and /anthropic/v1/messages for the model deepseek-flash to api.deepseek.com.
"""
import http.client
import json
import os
from pathlib import Path
import socketserver
from http.server import BaseHTTPRequestHandler
import sys

configuration = {}
if os.environ.get('PM_PROVIDER_ENV_FILE'):
    credential_file = Path(os.environ['PM_PROVIDER_ENV_FILE'])
    assert credential_file.stat().st_mode & 0o777 == 0o600, 'the credential file must have mode 600'
    for line in credential_file.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.removeprefix('export ').split('=', 1)
            configuration[key.strip()] = value.strip().strip('\"').strip("'")
credential = configuration.get('DEEPSEEK_API_KEY') or os.environ['DEEPSEEK_API_KEY']


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path not in ('/v1/chat/completions', '/anthropic/v1/messages'):
            self.send_error(404)
            return
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 12_000_000:
            self.send_error(413)
            return
        raw = self.rfile.read(size)
        body = json.loads(raw)
        if body.get('model') != 'deepseek-flash':
            self.send_error(403)
            return
        upstream = http.client.HTTPSConnection('api.deepseek.com', timeout=120)
        try:
            upstream.request('POST', self.path, body=raw,
                headers={'Authorization': 'Bearer ' + credential, 'Content-Type': 'application/json'})
            response = upstream.getresponse()
            self.send_response(response.status)
            self.send_header('Content-Type', response.getheader('Content-Type', 'application/json'))
            self.send_header('Connection', 'close')
            self.end_headers()
            while data := response.read1(65536):
                self.wfile.write(data)
                self.wfile.flush()
        except Exception:
            self.close_connection = True
        finally:
            upstream.close()
            self.close_connection = True


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

socket_path = Path(sys.argv[1])
assert not socket_path.exists()
with Server(str(socket_path), Handler) as server:
    os.chmod(socket_path, 0o600)
    print('provider_relay_ready', flush=True)
    try:
        server.serve_forever()
    finally:
        socket_path.unlink(missing_ok=True)
