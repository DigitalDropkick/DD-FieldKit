"""Build a disposable Debian Xfce arcade using the same verified base as Live."""
from pathlib import Path
import hashlib,re,subprocess,sys
A=Path(__file__).resolve().parent
W=A.parent/'live/work'
def digest(p,alg='sha256'):
    with p.open('rb') as f:return hashlib.file_digest(f,alg).hexdigest()
def build(dest,out):
    assert not dest.exists() and not dest.is_symlink()
    assert digest(W/'debian.iso')=='55970efe1bfe6455ce9d662a034d123cbfc16f9ac7a4a9db89f8e61b09de3faf'
    out.mkdir()
    layer=out/'layer'
    entry='''[Desktop Entry]
Type=Application
Name=Night Signals
Categories=Game;
Exec=/usr/bin/firefox-esr --no-remote --kiosk --private-window file:///opt/arcade/index.html
'''
    hidden='[Desktop Entry]\nHidden=true\nType=Application\nName=Disabled\n'
    for rel,data in {'opt/arcade/index.html':(A/'arcade.html').read_text(),
                     'etc/xdg/autostart/arcade.desktop':entry,
                     'usr/share/applications/night-signals.desktop':entry,
                     'etc/xdg/autostart/calamares-desktop-icon.desktop':hidden,
                     'usr/share/applications/calamares-install-debian.desktop':hidden,
                     'etc/firefox/policies/policies.json':'{"policies":{"DontCheckDefaultBrowser":true,"DisableTelemetry":true,"OverrideFirstRunPage":"","OverridePostUpdatePage":""}}'}.items():
        path=layer/rel
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(data)
        path.chmod(0o644)
        for p in path.parents:
            if p==out:break
            p.chmod(0o755)
    subprocess.run(['mksquashfs',layer,out/'zz-arcade.squashfs','-noappend','-all-root','-processors','2'],check=True)
    kernel=re.search(r'(/live/vmlinuz-[\w.+-]+)',(W/'grub.cfg').read_text())[1]
    init=kernel.replace('vmlinuz-','initrd.img-')
    flags='boot=live components quiet noswap nopersistence'
    files={'/live/zz-arcade.squashfs':out/'zz-arcade.squashfs'}
    for rel,data in {'/boot/grub/grub.cfg':f'''set timeout=5
set default=0
menuentry "DDK Night Signals | Play in RAM" {{
 linux {kernel} {flags} findiso=${{iso_path}}
 initrd {init}
}}
''',
                     '/isolinux/isolinux.cfg':f'''default arcade
prompt 0
label arcade
 linux {kernel}
 initrd {init}
 append {flags}
''','/live/filesystem.module':'filesystem.squashfs\nzz-arcade.squashfs\n'}.items():
        p=out/Path(rel).name
        p.write_text(data)
        files[rel]=p
    sums={}
    for alg in ('sha256','md5'):
        table={row.split('  .',1)[1]:row.split(' ',1)[0] for row in (W/('base-'+alg)).read_text().splitlines()}
        for k,p in files.items():table[k]=digest(p,alg)
        f=out/(alg+'sum.txt')
        f.write_text(''.join(table[k]+'  .'+k+'\n' for k in sorted(table)))
        sums['/'+f.name]=f
    args=['xorriso','-no_rc','-indev',W/'debian.iso','-outdev',dest,'-volid','DDK_ARCADE','-overwrite','on','-compliance','iso_9660_level=3:no_emul_toc']
    for key,p in {**files,**sums}.items():args+=['-map',p,key,'-chmod','0644',key,'--']
    subprocess.run(args+['-boot_image','any','replay','-commit','-end'],check=True)
    report=subprocess.check_output(['xorriso','-no_rc','-indev',dest,'-report_el_torito','plain'],text=True)
    assert 'BIOS' in report and 'UEFI' in report
if __name__=='__main__':build(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
