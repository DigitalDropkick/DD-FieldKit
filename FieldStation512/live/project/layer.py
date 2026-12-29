from pathlib import Path
import os,json,hashlib,shutil,sys,subprocess
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def make(work,project,metadata,out):
    os.umask(0o022)
    base=out/'layer';desk=base/'opt/fieldstation';app=desk/'app'
    base.mkdir(parents=True)
    def write(name,body,mode=0o644):
        p=base/name;p.parent.mkdir(exist_ok=True,parents=True);p.write_text(body);p.chmod(mode)
    def copy(p,d):
        d.parent.mkdir(exist_ok=True,parents=True);shutil.copyfile(p,d);d.chmod(0o644)
    for name,e in json.loads((metadata/'selected-packages.json').read_text()).items():
        deb=work/'debs'/(name+'.deb')
        assert digest(deb)==e['SHA256']
        subprocess.run(['dpkg-deb','-x',str(deb),str(base)],check=True)
    import tarfile
    for name,h in json.loads((metadata/'tailnet.json').read_text()).items():
        binary=work/name
        assert digest(binary)==h
        if name.endswith('.deb'):
            subprocess.run(['dpkg-deb','-x',str(binary),str(base)],check=True)
        else:
            with tarfile.open(binary) as tar:
                for prog,folder in [('tailscale','bin'),('tailscaled','sbin')]:
                    item=tar.getmember(name[:-4]+'/'+prog)
                    assert item.isfile()
                    dest=base/'usr/local'/folder/prog
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    with dest.open('xb') as fp:shutil.copyfileobj(tar.extractfile(item),fp)
                    dest.chmod(0o755)
    write('usr/local/bin/fieldstation-tailnet',(project/'fieldstation-tailnet').read_text(),0o755)
    write('etc/systemd/system/ddk-tailscale.service',(project/'ddk-tailscale.service').read_text())
    # ddk-lane: no ConditionPathExists here, it is evaluated before /mnt/FieldWork mounts.
    write('etc/systemd/system/ddk-lane.service',(project/'ddk-lane.service').read_text())
    lane_want=base/'etc/systemd/system/multi-user.target.wants/ddk-lane.service'
    lane_want.parent.mkdir(parents=True,exist_ok=True)
    lane_want.symlink_to('/etc/systemd/system/ddk-lane.service')
    for p in (project/'app').iterdir():
        if p.suffix in ('.py','.html','.json'):copy(p,app/p.name)
    # The optical source zip includes the compiled guest chart for stand-alone remasters.
    chart=project/'art/chart.html'
    if chart.exists():
        chart_html=chart.read_text()
    else:
        sys.path.insert(0,str(project.parents[1]/'tools'))
        from celestial import guest_chart
        chart_html=guest_chart()
    console=app/'console.html'
    console.write_text(console.read_text().replace('<!-- GUEST_CHART -->',chart_html))
    copy(work/'radio.json.gz',app/'radio.json.gz')
    for name in ['orbit.png','galaxy.jpg','banner.jpg','vesper.jpg']:copy(project/'art'/name,desk/'art'/name)
    for f in (work/'runtime').iterdir():
        copy(f,desk/'runtime'/f.name)
        if os.access(f,os.X_OK):(desk/'runtime'/f.name).chmod(0o755)
    cpudir=app/'cpu';cpudir.mkdir()
    release=work/'llama/llama-b13435'
    for spec in ['LICENSE','llama-completion','libllama-completion-impl.so','libggml.so*','libggml-base.so*','libggml-cpu-*.so','libllama.so*','libllama-common.so*']:
        for f in release.glob(spec):shutil.copy2(f,cpudir/f.name,follow_symlinks=False)
    for name,h in json.loads((metadata/'zim-tools.json').read_text()).items():
        binary=work/'zim-tools'/name
        assert digest(binary)==h
        copy(binary,cpudir/name);(cpudir/name).chmod(0o755)
    (base/'mnt/Atlas').mkdir(parents=True,exist_ok=True)
    # Also install the secondary client on the optical disc for Ubuntu.
    portable=out/'fieldstation'
    for f in [app/'models.json',app/'probe.py',app/'identity.py',app/'atlas.py',app/'radio.py',app/'radio.json.gz',app/'atlas.json',project/'Assistant.py',project/'art/orbit.png']:copy(f,portable/f.name)
    copy(project/'art/vesper.jpg',portable/'vesper.jpg')
    copy(project/'Tailnet-Ubuntu.sh',portable/'Tailnet-Ubuntu.sh')
    copy(metadata/'qwen-license',portable/'QWEN-LICENSE.txt')
    shutil.copytree(cpudir,portable/'cpu',symlinks=True)
    (portable/'cpu.json').write_text(json.dumps({p.name:digest(p) for p in cpudir.iterdir() if not p.is_symlink()},indent=2))
    for lib in 'Atk-1.0 Gdk-3.0 GdkX11-3.0 GdkPixbuf-2.0 Gtk-3.0 HarfBuzz-0.0 Pango-1.0 PangoCairo-1.0 cairo-1.0 freetype2-2.0 xlib-2.0'.split():
        p=Path('/usr/lib/x86_64-linux-gnu/girepository-1.0')/(lib+'.typelib')
        if (work/'typelibs').is_dir():p=work/'typelibs'/p.name
        if p.exists():copy(p,portable/'typelibs'/p.name)
    (portable/'START-HERE.txt').write_text('Open a terminal in this folder and run\\n\\npython3 -B Assistant.py\\n\\nFor text only, run python3 -B Assistant.py --cli\\n\\nUse on an x86-64 Linux desktop. Keep this disc attached.\\n'.replace('\\n','\n'))
    import saved
    saved.login(write)
    write('usr/local/bin/fieldstation',(project/'fieldstation').read_text(),0o755)
    write('usr/local/lib/fieldstation-mount',(project/'mount-work').read_text().replace('WORK_UUID',(work/'work-uuid').read_text().strip()),0o755)
    for d in ['mnt/TUF','mnt/FieldWork']:(base/d).mkdir(parents=True)
    entry='[Desktop Entry]\nName=FieldStation Live\nType=Application\nTerminal=false\nCategories=System;\nIcon=/opt/fieldstation/art/orbit.png\nExec=/usr/local/bin/fieldstation'
    write('etc/xdg/autostart/fieldstation.desktop',entry+' --autostart\n')
    write('usr/share/applications/fieldstation.desktop',entry+'\n')
    for n in ['etc/xdg/autostart/calamares-desktop-icon.desktop','usr/share/applications/calamares-install-debian.desktop']:write(n,'[Desktop Entry]\nHidden=true\nType=Application\nName=Disabled\n')
    mask=base/'etc/systemd/system/smartmontools.service';mask.parent.mkdir(exist_ok=True,parents=True);mask.symlink_to('/dev/null')
    xf='usr/share/desktop-base/profiles/xdg-config/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml'
    xml=subprocess.check_output(['unsquashfs','-cat',str(work/'root.sq'),xf],text=True).replace('/usr/share/images/desktop-base/default','/opt/fieldstation/art/galaxy.jpg')
    # New XFCE outputs default to the packaged backdrop before per-workspace keys exist.
    copy(project/'art/galaxy.jpg',base/'usr/share/backgrounds/xfce/xfce-blue.jpg')
    write(xf,xml)
    write('etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml',xml)
    subprocess.run(['mksquashfs',str(base),str(out/'zz-fieldstation.squashfs'),'-all-root','-comp','zstd','-Xcompression-level','8','-noappend','-no-progress','-processors','3'],check=True)
