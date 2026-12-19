from pathlib import Path
import os,sys,hashlib,shutil,json,subprocess,re
import layer,saved
P=Path(__file__).resolve().parent
L=P.parent;work=L/'work';meta=L/'meta'
release='DDK-FieldStation-Live-1.0-amd64.iso'
def make(number,dst,full):
    assert not dst.exists() and not dst.is_symlink()
    out=work/('build-'+number)
    out.mkdir()
    layer.make(work,P,meta,out)
    grub='''set default=0
set timeout=12
set gfxmode=800x600,auto
if loadfont /boot/grub/unicode.pf2; then
 insmod all_video
 insmod gfxterm
 insmod png
 insmod gfxmenu
 terminal_output gfxterm
 set theme=/boot/grub/galaxy.txt
 export theme
fi
'''
    bios='''ui vesamenu.c32
prompt 0
timeout 120
menu background bios.png
menu title DIGITAL DROPKICK    /    FIELDSTATION
menu color title * #ffadf5ea #00000000 *
menu color sel * #ff0c1022 #ff81e9d8 *
menu color unsel * #ffffffff #00000000 *
menu color border * #00000000 #00000000 *
menu rows 7
menu vshift 7
menu width 78
menu margin 4
'''
    theme='''title-text: ""
desktop-image: "boot.png"
desktop-color: "#0a1022"
+ boot_menu {
 left = 9%
 top = 32%
 width = 83%
 height = 47%
 item_height = 30
 item_padding = 5
 item_spacing = 5
 item_color = "#edefff"
 selected_item_color = "#61f7d3"
}
+ label {
 id = "__timeout__"
 left = 10%
 top = 80%
 color = "#b9b6ea"
 text = "Starting in %d seconds"
}
'''
    kernel=re.search(r'(/live/vmlinuz-[\w.+-]+)',(work/'grub.cfg').read_text())[1]
    initrd=kernel.replace('/vmlinuz-','/initrd.img-')
    for i,(label,extra) in enumerate([('FieldStation Saved                 -   80 GiB FieldWork','ddk.saved noautologin'),('Ubuntu Saved                       -   120 GiB VM via KVM','ddk.ubuntu'),('FieldStation Live   /   Temporary RAM session','ddk.ram'),('FieldStation Saved  /   Basic graphics','ddk.saved noautologin nomodeset'),('Debian Xfce desktop /   Temporary RAM session','ddk.desktop ddk.ram')]):
        flags='boot=live components username=ddropkick user-fullname=ddropkick quiet noswap noeject nopersistence '+extra
        grub+='menuentry "'+label+'" {\n linux '+kernel+' '+flags+' findiso=$'+'{iso_path}\n initrd '+initrd+'\n}\n'
        bios+='label boot'+str(i)+'\n menu label '+label+'\n'+(' menu default\n' if not i else '')+' linux '+kernel+'\n initrd '+initrd+'\n append '+flags+'\n'
    mapping={'/live/zz-fieldstation.squashfs':out/'zz-fieldstation.squashfs','/boot/grub/boot.png':P/'art/boot.png','/isolinux/bios.png':P/'art/bios.png'}
    mapping[initrd]=mapping['/live/initrd.img']=saved.make(work,out,initrd)
    for name,body in [('/boot/grub/galaxy.txt',theme),('/boot/grub/grub.cfg',grub),('/isolinux/isolinux.cfg',bios),('/live/filesystem.module','filesystem.squashfs\nzz-fieldstation.squashfs\n')]:
        p=out/Path(name).name;p.write_text(body);mapping[name]=p
    for f in (out/'fieldstation').rglob('*'):
        if f.is_file() or f.is_symlink():mapping['/'+f.relative_to(out).as_posix()]=f
    specs=json.loads((P/'app/models.json').read_text())
    for m in specs if full else specs[:1]:
        model=work/'models'/m['file']
        assert model.stat().st_size==m['size']
        mapping['/fieldstation/'+m['file']]=model
    sums={}
    for alg in ['sha256','md5']:
        old=(work/('base-'+alg)).read_text().splitlines()
        table={s.split('  .',1)[1]:s.split(' ',1)[0] for s in old}
        for key,p in mapping.items():
            if p.is_symlink():continue
            with p.open('rb') as f:h=hashlib.file_digest(f,alg).hexdigest()
            if alg=='sha256' and key.endswith('.gguf'):assert h==next(m['sha256'] for m in specs if m['file']==p.name)
            table[key]=h
        file=out/(alg+'sum.txt')
        file.write_text(''.join(table[k]+'  .'+k+'\n' for k in sorted(table)))
        sums['/'+file.name]=file
    args=['xorriso','-no_rc','-indev',str(work/'debian.iso'),'-outdev',str(dst),'-volid','DDK_FIELDSTATION','-overwrite','on','-compliance','iso_9660_level=3:no_emul_toc']
    for name,p in {**mapping,**sums}.items():
        args.extend(['-map',str(p),name])
        if not p.is_symlink():args.extend(['-chmod','0755' if p.name in ('llama-completion','zimdump','zimsearch') else '0644',name,'--'])
    args.extend(['-chmod','0755','/fieldstation','/fieldstation/cpu','/fieldstation/typelibs','--','-boot_image','any','replay','-commit','-end'])
    subprocess.run(args,check=True)
    lines=subprocess.check_output(['xorriso','-no_rc','-indev',str(dst),'-report_el_torito','plain'],text=True)
    print(lines)
    assert 'BIOS' in lines and 'UEFI' in lines
if __name__=='__main__':make(sys.argv[1],Path(sys.argv[2]).resolve(),sys.argv[3]=='full')
