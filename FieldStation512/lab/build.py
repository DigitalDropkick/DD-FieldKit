import base64, hashlib, shutil
from pathlib import Path
base=Path(__file__).resolve().parent
out=base/'bundle'
tools=out/'Tools/Night-Shift'
tools.mkdir(parents=True,exist_ok=True)
for src in (base/'drive').iterdir():
    if src.is_file():shutil.copyfile(src,tools/src.name)
for name in ('orbit.png','banner.jpg'):
    shutil.copyfile(base.parent/'live/project/art'/name,tools/name)
s=(base/'bench.html').read_text()
assert s.count('@art@')==1
page=out/'NIGHT-SHIFT.html'
page.write_text(s.replace('@art@',base64.b64encode((tools/'banner.jpg').read_bytes()).decode()))
paths=[page]+[tools/n for n in ('README.txt','banner.jpg','images.json','live_lab.py','orbit.png','ui.py')]
(tools/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(out))+'\n' for p in paths))
