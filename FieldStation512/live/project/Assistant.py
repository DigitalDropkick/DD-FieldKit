#!/usr/bin/python3
"""Offline GTK client for the Ubuntu guest and Acer. Also supports terminal-only sessions."""
import os,sys,tempfile,shutil,hashlib,json,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parent
os.environ['GI_TYPELIB_PATH']=str(ROOT/'typelibs')
sys.path.insert(0,str(ROOT))
import probe,identity
probe.MODEL_DIR=ROOT
def run(question,model):
    obj=probe.scan()
    obj['platform']='Acer' if '--acer' in sys.argv else 'Ubuntu'
    return probe.advise(dict(question=question,model=model),obj)
def cli():
    c=probe.choices()
    print('FieldStation | Offline repair assistant   •   Verify all suggestions.')
    for m in c['models']:print(m['id'],m['reason'] or ('Recommended' if m['id']==c['recommended'] else 'Available'))
    model=input('Model [auto] ').strip() or 'auto'
    print('Atlas: /books, /find terms, /ask @book question, /read book:number')
    print(run(input('Question (leave out customer data) '),model)['text'])
def gui():
    import gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk,GLib,Gdk
    Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme',True)
    w=Gtk.Window(title='FieldStation  •  Local assistant');w.set_default_size(735,560)
    w.set_icon_from_file(str(ROOT/'orbit.png'))
    css=Gtk.CssProvider()
    css.load_from_data(b'window {background:#0d1021;color:#e6ebff} label {font-size:15px} entry,button,combobox {padding:8px} #title {color:#83ebd8;font-size:24px;font-weight:bold} textview text {background:#171a32;color:#eef1ff;font-size:16px}')
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=11);box.set_border_width(24);w.add(box)
    def label(s):
        l=Gtk.Label(label=s,xalign=0);l.set_line_wrap(True);box.pack_start(l,False,False,0);return l
    hero=Gtk.Box(spacing=10)
    hero.set_name('sky')
    box.pack_start(hero,False,False,0)
    css_sky=Gtk.CssProvider()
    wallpaper=ROOT/'vesper.jpg'
    image=',url("'+wallpaper.as_uri()+'")' if wallpaper.is_file() else ''
    css_sky.load_from_data(('#sky {background-image:linear-gradient(to right,#071328,rgba(5,10,28,.88),rgba(5,10,28,.14))'+image+';background-position:center;background-size:cover;border:1px solid #344664;border-radius:10px;padding:12px} #sky label {color:#eef8ff;font-size:22px;font-weight:bold}').encode())
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css_sky,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    from gi.repository import GdkPixbuf
    hero.add(Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ROOT/'orbit.png'),44,44,True)))
    hero.add(Gtk.Label(label='FieldStation  /  Offline assistant'))
    c=probe.choices()
    label(f"{c['available']} GiB available  ·  {c['threads']} CPU threads  ·  No internet required")
    menu=Gtk.ComboBoxText()
    menu.append('auto','Automatic  ·  '+('Qwen3 '+c['recommended'] if c['recommended'] else 'No model fits'))
    for m in c['models']:
        if not m['reason']:menu.append(m['id'],m['label']+'  ·  '+str(m['min_free'])+' GiB free')
    menu.set_active(0);box.pack_start(menu,False,False,0)
    q=Gtk.Entry();q.set_max_length(640);q.set_placeholder_text('Ask a question. Leave out client details and secrets.');box.pack_start(q,False,False,0)
    label('Atlas  ·  /find @field M6    /find @ifixit battery   /read book:number   /books for all collections')
    buttons=Gtk.Box(spacing=6);box.pack_start(buttons,False,False,0)
    a=Gtk.Button(label='Ask offline');search=Gtk.Button(label='Search library');books=Gtk.Button(label='List books')
    for obj in [a,search,books]:buttons.pack_start(obj,True,True,0)
    area=Gtk.ScrolledWindow();out=Gtk.TextView();out.set_wrap_mode(Gtk.WrapMode.WORD_CHAR);out.set_editable(False)
    for side in ('left','right','top','bottom'):getattr(out,'set_'+side+'_margin')(16)
    area.add(out);box.pack_start(area,True,True,0)
    label('Answers can be wrong. Verify advice before taking action. Nothing runs automatically.')
    last=['','','auto']
    notes=Gtk.Button(label='Context & continuity')
    box.pack_start(notes,False,False,0)
    def edit(*args):
        data=probe.scan();data['platform']='Acer' if '--acer' in sys.argv else 'Ubuntu'
        identity.edit(w,data,*last)
    notes.connect('clicked',edit)
    def finish(text):
        out.get_buffer().set_text(text)
        for obj in [menu,q,a,notes,search,books]:obj.set_sensitive(True)
        return False
    def ask(*args):
        text=q.get_text().strip()
        if args and args[0]==books:text='/books'
        elif args and args[0]==search and not text.startswith('/'):text='/find '+text if text else '/books'
        text=text[:640]
        if not text or not a.get_sensitive():return
        model=menu.get_active_id()
        for obj in [menu,q,a,notes,search,books]:obj.set_sensitive(False)
        out.get_buffer().set_text('Thinking locally…')
        def work():
            try:
                r=run(text,model);last[:]=[text,r['text'],model];answer=r['model']+'\n\n'+r['text']
            except ValueError as e:answer=str(e)
            except Exception:answer='Local inference was unavailable. Verify the disc and try a smaller model.'
            GLib.idle_add(finish,answer)
        threading.Thread(target=work,daemon=True).start()
    w.connect('delete-event',lambda *args:not a.get_sensitive())
    w.connect('destroy',Gtk.main_quit);a.connect('clicked',ask);search.connect('clicked',ask);books.connect('clicked',ask);q.connect('activate',ask)
    w.show_all()
    if '--check' in sys.argv:GLib.timeout_add(750,lambda:Gtk.main_quit())
    Gtk.main()
if __name__=='__main__':
    os.umask(0o077)
    # An optical disc can be mounted noexec. Keep the CPU runtime in a private temporary directory.
    cache=Path.home()/'.cache';cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache,prefix='ddk-inference-') as folder:
        probe.ROOT=Path(folder)
        cpu=probe.ROOT/'cpu';cpu.mkdir()
        for name,h in json.loads((ROOT/'cpu.json').read_text()).items():
            p=ROOT/'cpu'/name
            if p.is_symlink():continue
            if hashlib.sha256(p.read_bytes()).hexdigest()!=h:raise SystemExit('CPU runtime integrity check failed.')
            shutil.copyfile(p,cpu/name);(cpu/name).chmod(0o700)
        for p in (ROOT/'cpu').iterdir():
            if p.is_symlink():(cpu/p.name).symlink_to(os.readlink(p))
        if '--cli' in sys.argv or not os.environ.get('DISPLAY'):cli()
        else:
            try:gui()
            except (ImportError,ValueError):cli()
