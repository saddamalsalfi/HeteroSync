"""Loopback-only HTTP console. Start with py -3.12 -m heterosync.desk."""
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import webbrowser

from .control import Controller, error_code

WEB = Path(__file__).with_name('web')
FILES = {'/':('index.html','text/html'), '/app.css':('app.css','text/css'),
         '/app.js':('app.js','text/javascript'), '/mark.svg':('mark.svg','image/svg+xml')}


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def respond(self, code, body, content='application/json'):
        if not isinstance(body,bytes):
            body = json.dumps(body,ensure_ascii=False).encode('utf8')
        self.send_response(code)
        self.send_header('Content-Type',content+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; object-src 'none'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; connect-src 'self'")
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def do_GET(self):
        if self.headers.get('Host') != self.server.address or self.path not in FILES:
            return self.respond(404,{})
        filename, mime = FILES[self.path]
        self.respond(200,(WEB/filename).read_bytes(),mime)

    def do_POST(self):
        if (self.headers.get('Host')!=self.server.address or
                self.headers.get('Origin')!='http://'+self.server.address or
                self.headers.get_content_type()!='application/json' or
                not self.path.startswith('/api/') or
                not hmac.compare_digest(self.headers.get('X-HS-Session','').encode(),self.server.token.encode())):
            return self.respond(403,{'error':'SESSION'})
        try:
            n = int(self.headers.get('Content-Length','0'))
            if not 2<=n<=98304:
                return self.respond(400,{'error':'INPUT'})
            payload = json.loads(self.rfile.read(n))
            result = self.server.controller.call(self.path[5:],payload)
        except Exception as exc:
            return self.respond(400,{'error':error_code(exc)})
        self.respond(200,result)


class Console(ThreadingHTTPServer):
    def __init__(self,path,port=8775):
        super().__init__(('127.0.0.1',port),Handler)
        self.address = '127.0.0.1:'+str(self.server_port)
        self.token = secrets.token_urlsafe(32)
        self.controller = Controller(path)

    def handle_error(self,*args):
        pass

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(12)
        return sock,addr

    def close_jobs(self):
        self.controller.cancel.set()
        if self.controller.thread:
            self.controller.thread.join()


def main():
    try:
        import pyodbc
    except ImportError:
        pass  # SQLite needs no external database driver.
    else:
        pyodbc.pooling = False
    folder = Path(os.getenv('LOCALAPPDATA',Path.home()))/'HeteroSync'
    folder.mkdir(exist_ok=True,mode=0o700)
    try:
        server = Console(folder/'desk.sqlite')
    except OSError:
        sys.exit('Port 8775 is busy. Close the previous HeteroSync console before restarting.')
    with server:
        from ..knowledge import store
        print('Checking UDMSR reference data...', flush=True)
        state = store.first_run()
        print('UDMSR:', state['state'], state.get('version',''), flush=True)
        url='http://'+server.address+'/#'+server.token
        print('HeteroSync | Local session only. Keep this window open. Ctrl+C to exit.')
        print('If your browser did not start, open this private URL:\n'+url,flush=True)
        threading.Timer(.4,webbrowser.open,args=(url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.close_jobs()


if __name__=='__main__':
    main()
