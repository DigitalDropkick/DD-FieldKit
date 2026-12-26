from html import escape
from pathlib import Path
from urllib.parse import quote

HERE=Path(__file__).resolve().parent

def shortcuts(base,out):
    more=out/'Tools/Shortcuts'
    more.mkdir()
    # Windows AutoPlay entry: Windows 10/11 shows a prompt on insert; it no
    # longer silently runs USB programs. The picker itself stays signed-data only.
    (out/'autorun.inf').write_bytes((HERE/'autorun.inf').read_bytes())
    (out/'Tools/0-Library.html').write_bytes((HERE/'start.html').read_bytes())
    (out/'0-START.html').write_text('<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta http-equiv="refresh" content="0;url=Tools/0-Library.html"><title>FieldStation</title></head>'
        '<body><a href="Tools/0-Library.html">Open FieldStation</a></body></html>\n')
    items=[]
    for folder in ['Tools/Atlas/Linux','Tools/Atlas/Linux-ARM','My-Tools/Linux']:
        for f in sorted((base/folder).iterdir()):
            if f.name.startswith('.') or not f.is_file():continue
            # Link public packages only. Enrollment and private tools stay in Ready.
            if folder=='My-Tools/Linux' and not f.name.startswith('testdisk-'):continue
            label=('ARM · ' if folder.endswith('ARM') else '') + f.name
            url=quote(f.relative_to(base).as_posix())
            items.append(f'<a class="link" download href="{url}">{escape(label)}</a>')
    if not items:raise ValueError('Missing Linux packages')
    (out/'1-Tools-Linux.html').write_text((HERE/'linux.html').read_text().replace('@PACKAGES@','\n'.join(items)))
    (out/'1-Tools-Mac.html').write_bytes((HERE/'mac.html').read_bytes())
    for system in ['Mac.command','Linux.sh']:
        (more/('WiFi-'+system)).write_text('#!/bin/sh\nset -eu\ncd -P -- "$(dirname -- "$0")/../.."\nexec "./1-START-'+system+'"\n')
    for label,target in [('WiFi-Windows','1-START-Windows.cmd'),('Enroll-Windows','2-ENROLL-Windows.cmd')]:
        (more/(label+'.cmd')).write_text('@echo off\r\nsetlocal DisableDelayedExpansion\r\n"%~dp0..\\..\\'+target+'"\r\n')
