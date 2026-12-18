"""Self-contained, printable service reports with a portable baseline."""
import json,base64,re,html,os
from pathlib import Path
def metrics(s):
    m={'Observed UTC':s['time'],'Hardware':s['machine'],'Firmware':s['firmware'],'Processor':s['cpu'],
       'Logical CPUs':str(s['threads']),'Installed usable RAM':str(s['memory'].get('MemTotal','?'))+' GiB',
       'Available RAM':str(s['memory'].get('MemAvailable','?'))+' GiB','Display adapters':', '.join(s['gpu']) or 'Unavailable'}
    for d in s['disks']:
        name=d['device'];label='Drive '+name
        m[label]=f"{d['model']} / {d['gb']} GB"+(' / USB' if d['usb'] else '')
        h=s['smart'].get(name)
        m[label+' SMART']=h['health'] if h else 'Not queried'
        if h:
            if h['c'] is not None:m[label+' temperature']=str(h['c'])+' °C'
            if h['used'] is not None:m[label+' endurance used']=str(h['used'])+'%'
            for k,v in h['flags']:m[label+' '+k]=str(v)
    for i,b in enumerate(s['battery'],1):
        for k,t,unit in [('charge','charge','%'),('capacity','design capacity remaining','%'),('cycles','cycles','')]:
            if b[k] is not None:m[f'Battery {i} '+t]=str(b[k])+unit
    for i,t in enumerate(s['temps'],1):m[f"Sensor {i} / "+t['name']]=str(t['c'])+' °C'
    for i,d in enumerate(s['net']['adapters'],1):
        m[f"Link {i} / "+d['kind']]=('Carrier' if d['link'] else 'No carrier')+(' / '+str(d['speed'])+' Mbps' if d['speed'] else '')
    for k in (4,6):m[f'IPv{k} default route']='Present' if s['net']['route'+str(k)] else 'Absent'
    m['Resolver entry']='Present' if s['net']['resolver'] else 'Absent'
    t=s.get('test')
    m['Manual internet check']=('DNS '+t['dns']+' / '+t['https']+' / '+str(t['ms'])+' ms') if t else 'Not requested'
    return {str(k)[:120]:str(v)[:500] for k,v in list(m.items())[:300]}
def load(blob):
    if len(blob)>1024**2:raise ValueError('Use a FieldStation HTML report smaller than 1 MiB.')
    hit=re.search(rb'<!--DDK_SNAPSHOT_V1 ([A-Za-z0-9+/=]+)-->',blob)
    if not hit:raise ValueError('Choose a report created by FieldStation Live.')
    try:m=json.loads(base64.b64decode(hit[1],validate=True))
    except Exception:raise ValueError('Unreadable report data.') from None
    if not isinstance(m,dict) or 'Observed UTC' not in m or 'Hardware' not in m or len(m)>300 or not all(isinstance(v,str) and len(v)<=500 and len(k)<=120 for k,v in m.items()):
        raise ValueError('Unexpected report structure.')
    return m
def render(before,after):
    esc=html.escape
    snap=base64.b64encode(json.dumps(after,separators=(',',':')).encode()).decode()
    title='Before and after' if before else 'Bench inspection'
    mark=base64.b64encode((Path(__file__).resolve().parent.parent/'art/orbit.png').read_bytes()).decode()
    result=f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';img-src data:;style-src 'unsafe-inline'">
<title>Digital Dropkick | {title}</title><style>body{{font:15px/1.5 system-ui;max-width:980px;padding:4%;margin:auto;color:#172442}}header{{border-top:6px solid #6952ae;padding-top:16px}}b{{color:#513b9d}}h1{{margin:.3em 0}}
table{{width:100%;border-collapse:collapse}}td,th{{text-align:left;padding:9px;overflow-wrap:anywhere;border-bottom:1px solid #c2c9d8;vertical-align:top}}th{{color:#312363}}td:first-child{{font-weight:600;width:28%}}tr{{break-inside:avoid}}.changed{{background:#e9f2fe}}p{{color:#435069}}@media print{{body{{padding:0;font-size:11px}}}}
header img{{width:44px;vertical-align:middle;margin-right:10px}}
@media screen{{html{{background:#050a15}}body{{color:#e7f3ff}}header{{padding:24px;border:1px solid #355678;background:radial-gradient(ellipse at 100% -35%,#72436c,transparent 62%),linear-gradient(133deg,#132946,#0c1223);border-radius:16px}}th,b{{color:#89ecec}}td,th{{border-color:#26425c}}.changed{{background:#193458}}p{{color:#b8cbe0}}table{{margin-top:22px}}}}
</style>
<header><img alt="" src="data:image/png;base64,{mark}"><b>DIGITAL DROPKICK &nbsp; / &nbsp; FIELDSTATION LIVE 1.0</b><h1>{title}</h1>
<p>Live Debian session on the tested PC. Review the drive models and capacities when comparing sessions. Device names may change. Observations alone cannot certify hardware health.</p></header>
<table><thead><tr><th>Reading</th>{'<th>Before</th>' if before else ''}<th>{'After' if before else 'Observed'}</th></tr></thead><tbody>"""
    for k in dict.fromkeys([*(before or {}),*after]):
        was=(before or {}).get(k,'—');now=after.get(k,'—')
        cls='changed' if before and was!=now else ''
        result+=f'<tr class="{cls}"><td>{esc(k)}</td>'+('<td>'+esc(was)+'</td>' if before else '')+'<td>'+esc(now)+'</td></tr>'
    return result+f"""</tbody></table><p>Highlighted changes can include normal fluctuations. SMART findings are device reports. An unavailable reading is inconclusive. No service action is implied. No customer files, IP addresses, disk serial numbers or assistant conversation are in this report.</p><!--DDK_SNAPSHOT_V1 {snap}--></html>"""
def save(path,page):
    with Path(path).open('x',encoding='utf-8') as f:
        f.write(page);f.flush();os.fsync(f.fileno())
