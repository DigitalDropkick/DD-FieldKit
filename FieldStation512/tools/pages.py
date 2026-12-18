"""Build the file: pages from the local, approved content only."""
import gzip,json,base64,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[1]
out=root/'build'
def page(template,where,**slots):
    style=(root/'library/style.css').read_text()
    style=style.replace('@ART@',base64.b64encode((root/'live/project/art/banner.jpg').read_bytes()).decode())
    text=(root/template).read_text().replace('@CSS@',style)
    for k,data in slots.items():
        tag='@'+k+'@'
        assert text.count(tag)==1
        text=text.replace(tag,json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c'))
    (out/where).write_text(text)
def build():
    out.mkdir(exist_ok=True)
    with gzip.open(root/'live/work/radio.json.gz') as file:
        page('radio/radio.html','RADIO.html',DATA=json.load(file))
    page('radio/scope.html','SCOPE.html')
    shutil.copyfile(root/'arcade/arcade.html',out/'ARCADE.html')
    if (root/'catalog/additions.json').exists():
        items=json.loads((root/'catalog/additions.json').read_text())
        definition=next(x['title'] for x in items if x['group']=='Definitions')
        guides=(root/'incident/guide.txt').read_text().strip().split('\n---\n')
        scenarios=json.loads((root/'incident/scenarios.json').read_text())
        page('incident/desk.html','INCIDENT.html',SCENARIOS=scenarios,GUIDES=guides,VIRUS=definition)
        page('library/atlas.html','FIELD-ATLAS.html',DATA=json.loads((root/'catalog/additions.json').read_text()))
if __name__=='__main__':build()
