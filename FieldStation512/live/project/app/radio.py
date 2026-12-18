"""In-memory full-text search over the radio manuals on the Live disc."""
import functools
import gzip
import json
from pathlib import Path
import re

NAMES={'case':'Incident desk','field':'Three-radio field cards','mesh':'Meshtastic','sdr':'Receiver manuals','wx':'NOAA station directory','packet':'Dire Wolf and packet radio','wsjt':'WSJT-X manual'}
TERMS={
'case':'incident cellular clamav scan cyber cyberattack fraud clicked scammer number phishing link bank unauthorized payment checklist browser takeover sticky keys locked lockout malware ransomware sweep support scam security recent password login admin account bitlocker efs compromise signs suspicious persistence defender antivirus remote timeline remediation breach hayabusa xprotect osquery cyber virus infection hacked',
'field':'heltec v3 rak rak4631 m6 roof muziworks solar handheld check beacon telemetry georgetown mesh packet sdr radio outage coverage solar rooftop antenna whip range broadcast',
'mesh':'meshtastic mesh heltec lora rak rak4631 wisblock m6 t114 esp32 solar roof radio node preset telemetry range channel hops repeater nrf52 meshcore esp32 client',
'sdr':'sdr sdrangel gqrx sigmf rtl rtlsdr radio iq antenna gain receiver waveform demodulation fft waterfall spaceweather geomagnetic solar',
'wx':'county noaa nwr weather same kih41 kzz48 lexington georgetown',
'packet':'direwolf dire wolf packet ax25 tnc aprs kiss',
'wsjt':'wsjt wsjtx ft8 ft4 jt65 wspr ham'}
@functools.lru_cache(maxsize=1)
def load():
    with gzip.open(Path(__file__).with_name('radio.json.gz'),'rt',encoding='utf-8') as f:
        return json.load(f)
@functools.lru_cache(maxsize=8)
def index(k):
    return [(' '+re.sub('[^a-z0-9]+',' ',title.lower())+' ',' '+re.sub('[^a-z0-9]+',' ',body.lower())+' ') for title,body,_ in load()[k]]
def article(k,i):
    if i<1 or i>len(load()[k]):return ''
    title,body,url=load()[k][i-1]
    return title+'\n'+url+'\n\n'+body
def search(k,words):
    out=[]
    needles=[' '+w+' ' for w in words]
    if k=='case' and any(w in words for w in ('password','bitlocker','sticky','lockout','administrator','locked')):needles=[' password ',' administrator ',' recovery ']
    if k=='wx' and 'georgetown' in words:needles=[' scott ',' ky ']
    for i,(name,body) in enumerate(index(k)):
        hits=sum(w in body or w in name for w in needles)
        if hits==0:continue
        titles=sum(w in name for w in needles)
        if k=='wx' and not titles and not any(w in body for w in needles if w.strip() not in TERMS['wx'].split()):continue
        score=68+hits*35+titles*25+min(18,sum(body.count(w) for w in needles))
        if k=='field':score+=27
        out.append((score,k,i+1,load()[k][i][0]))
    return sorted(out,key=lambda r:-r[0])[:5]
