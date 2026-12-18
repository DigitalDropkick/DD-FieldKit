"""Run from a checkout. An optional built library checks file handoff without opening tabs."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'live/picker/app'),str(ROOT.parent/'Fieldstation/app')]
import fieldstation

def trial(drive,checks):
    with patch.object(fieldstation,'LIBRARY',checks), patch.object(fieldstation.webbrowser,'open',return_value=True) as browser:
        with fieldstation.LauncherServer(SimpleNamespace(drive=drive)) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                def post(data):
                    request=urllib.request.Request(server.url+'library',data=json.dumps(data).encode(),
                        headers={'Content-Type':'application/json','Origin':server.origin})
                    try:
                        with urllib.request.urlopen(request,timeout=4) as response:return response.status
                    except urllib.error.HTTPError as error:
                        error.close()
                        return error.code
                for name in checks:
                    assert post({'page':name})==200
                    browser.assert_called_once_with((drive/name).as_uri(),new=2)
                    browser.reset_mock()
                for invalid in [{},dict(page='file:///'),dict(page=None),dict(page='../page.html'),
                                dict(page=next(iter(checks)),extra=True),dict(page=['anything'])]:
                    assert post(invalid)==400
                if len(checks)==1:
                    name=next(iter(checks))
                    (drive/name).write_text('Changed')
                    assert post({'page':name})==400
                    (drive/name).rename(drive/'moved')
                    (drive/'moved').write_text('Fixture')
                    (drive/name).symlink_to(drive/'moved')
                    assert post({'page':name})==400
                browser.assert_not_called()
            finally:
                server.shutdown()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        f=Path(tmp)/'fixture.html'
        f.write_text('Fixture')
        trial(f.parent,{f.name:hashlib.sha256(f.read_bytes()).hexdigest()})
    print('PASS named page handoff, changed content, links and malformed inputs')
    if len(sys.argv)==2:
        assert len(fieldstation.LIBRARY)==8
        trial(Path(sys.argv[1]).resolve(),fieldstation.LIBRARY)
        print('PASS eight packaged pages through the picker HTTP handler with browser launch mocked')
