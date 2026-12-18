"""Start a verified, loopback-only Meshtastic Web client. No device access by the server."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import gzip,hashlib,mimetypes,sys,tarfile,webbrowser,urllib.parse

FILE='Meshtastic-web-v2.8.2.tar'
DIGEST='16f35b300ea47b95de3dd91c0da3dd92f8067003d35996a866932b749079fdec'
def read_assets(path):
    if path.is_symlink() or path.stat().st_size!=2918400:raise ValueError('Check the release file.')
    assets={}
    with path.open('rb') as f:
        if hashlib.sha256(f.read()).hexdigest()!=DIGEST:raise ValueError('Web build failed SHA-256 verification.')
        f.seek(0)
        with tarfile.open(fileobj=f,mode='r:') as t:
            for member in t:
                if not member.isfile() or not member.name.endswith('.gz'):continue
                name='/'+member.name.removeprefix('./')[:-3]
                assets[name]=gzip.decompress(t.extractfile(member).read())
    if '/index.html' not in assets:raise ValueError('Missing client.')
    return assets

class Local(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def do_GET(self):
        origin='127.0.0.1:'+str(self.server.server_port)
        if self.headers.get('Host')!=origin or self.headers.get('Sec-Fetch-Site','none') not in ('same-origin','none'):
            self.send_error(403)
            return
        path=urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if path.startswith('/i18n/locales/en-US/'):path=path.replace('/en-US/','/en/')
        if path=='/' or (path not in self.server.assets and 'text/html' in self.headers.get('Accept','')):path='/index.html'
        if path not in self.server.assets:
            self.send_error(404)
            return
        data=self.server.assets[path]
        ct={'.js':'text/javascript','.wasm':'application/wasm','.json':'application/json'}.get(Path(path).suffix) or mimetypes.guess_type(path)[0] or 'application/octet-stream'
        self.send_response(200)
        self.send_header('Content-Type',ct)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; connect-src 'self'; frame-src 'none'; worker-src blob:; img-src 'self' data: blob:; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; form-action 'none'; base-uri 'none'")
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

def main():
    assets=read_assets(Path(__file__).resolve().parent/FILE)
    with ThreadingHTTPServer(('127.0.0.1',0),Local) as server:
        server.assets=assets
        url='http://127.0.0.1:'+str(server.server_port)+'/'
        print('Open in a private Chromium window on a trusted host. Close the window and press Ctrl+C when finished.',flush=True)
        print(url,flush=True)
        if '--open' in sys.argv:webbrowser.open(url)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
if __name__=='__main__':main()
