"""Only the approved note persists. Keep machine context out of persona storage."""
from pathlib import Path
import os,stat,tempfile
WORK=Path('/mnt/FieldWork')
def location(data):
    if data.get('platform')=='Ubuntu':return Path.home()/'.local/share/fieldstation-ubuntu'
    if data.get('platform')=='Acer':return Path.home()/'.local/share/fieldstation-acer'
    if WORK.is_mount() and os.access(WORK,os.W_OK):return WORK/'.fieldstation-live'
    return Path.home()/'.local/share/fieldstation-temporary'
def read(data):
    d=location(data);p=d/'continuity.txt'
    if not p.exists():return ''
    if d.is_symlink() or p.is_symlink() or not p.is_file() or p.stat().st_size>3200:raise ValueError('Check the saved note before continuing.')
    return p.read_text(encoding='utf-8')[:650]
def save(data,old,text):
    if not isinstance(text,str) or len(text)>650:raise ValueError('Use up to 650 characters.')
    d=location(data);d.mkdir(exist_ok=True,parents=True,mode=0o700)
    if d.is_symlink() or d.stat().st_uid!=os.getuid() or d.stat().st_mode&0o077:raise ValueError('The notes folder must be private.')
    if read(data)!=old:raise ValueError('The saved note changed. Reopen it.')
    with tempfile.NamedTemporaryFile(dir=d,mode='w',encoding='utf-8',delete=False) as f:
        f.write(text.strip());f.flush();os.fsync(f.fileno())
    os.replace(f.name,d/'continuity.txt')
    fd=os.open(d,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
def context(data,active='automatic'):
    platform=data.get('platform')
    live_vm=data.get('machine','').endswith('DDK Live VM')
    if platform=='Ubuntu':
        where='Ubuntu Workstation VM. The same 120 GiB SSD disk follows you from Linux or Ventoy. It is separate from Live.'
    elif platform=='Acer':
        where='Acer Linux host. Your storage is internal. Both TUF guests are separate.'
    else:
        where='Debian FieldStation Live '+('VM.' if live_vm else 'session.')
        where+=(' The 80 GiB FieldWork disk on the TUF is shared by Live VM and Ventoy boots. Only files saved there persist.' if location(data).parent==WORK else ' Temporary session. Notes will disappear on shutdown.')
    mem=data['memory']
    return ('Addam runs Digital Dropkick, LLC, a repair shop and MSP in Georgetown, Kentucky. '
            'You are an independent local assistant. No fixed persona. '+where+
            (' Virtual devices, CPU threads and RAM reflect guest allocation, not all physical hardware.' if platform=='Ubuntu' or live_vm else ' Measurements describe the running system.')+
            f" CPU: {data['cpu'][:70]}, {data['threads']} threads. RAM: {mem.get('MemTotal','?')} GiB usable, {mem.get('MemAvailable','?')} free. "
            'Threads affect speed. Free RAM limits model size. SSD space stores files. '
            'Four Qwen3 weight sets (0.6B, 1.7B, 4B, 8B) are alternatives. One runs at a time on CPU. '
            f'Active selection: {active}. Continuity comes from your own notes across models, not retraining.')
def edit(parent,data,question='',answer='',model='auto'):
    from gi.repository import Gtk,GLib
    import threading,probe
    old=read(data)
    d=Gtk.Dialog(title='Context & continuity',transient_for=parent,modal=True)
    d.add_buttons('Cancel',Gtk.ResponseType.CANCEL,'Save this note',Gtk.ResponseType.OK)
    b=d.get_content_area();b.set_border_width(18);b.set_spacing(10)
    def label(s):
        v=Gtk.Label(label=s,xalign=0);v.set_max_width_chars(74);v.set_line_wrap(True);b.add(v);return v
    label(context(data,model))
    label('My note · '+str(location(data)/'continuity.txt'))
    area=Gtk.TextView();area.set_wrap_mode(Gtk.WrapMode.WORD_CHAR);area.set_size_request(500,142);buf=area.get_buffer();buf.set_text(old);b.add(area)
    status=label('Edit or clear this note. Up to 650 characters. No client details or secrets. Only Save changes the file.')
    busy=[False]
    if question and answer:
        propose=Gtk.Button(label='Suggest an updated note from the last exchange')
        b.add(propose)
        def done(s):
            busy[0]=False;propose.set_sensitive(True);area.set_sensitive(True)
            d.set_response_sensitive(Gtk.ResponseType.OK,True)
            if s:
                buf.set_text(s[:650]);status.set_text('Review this proposed replacement. Cancel keeps the original.')
            else:status.set_text('Suggestion unavailable. You can edit the note yourself.')
            return False
        def begin(button):
            busy[0]=True;propose.set_sensitive(False);area.set_sensitive(False)
            d.set_response_sensitive(Gtk.ResponseType.OK,False);status.set_text('Reflecting locally…')
            def fn():
                request='Write a short first-person continuity note reflecting how you want to grow from this exchange. Carry forward relevant preferences from your earlier note. No client facts, commands or identifying details. Return only the new note in under 450 characters. Exchange: '+question[:140]+' / '+answer[:180]
                try:s=probe.advise(dict(question=request[:640],model=model),data)['text']
                except Exception:s=''
                GLib.idle_add(done,s)
            threading.Thread(target=fn,daemon=True).start()
        propose.connect('clicked',begin)
    d.connect('delete-event',lambda *a:busy[0]);d.show_all()
    try:
        while True:
            v=d.run()
            if busy[0]:continue
            if v!=Gtk.ResponseType.OK:break
            try:
                save(data,old,buf.get_text(*buf.get_bounds(),True));break
            except (OSError,ValueError) as e:status.set_text(str(e)[:140])
    finally:d.destroy()

def fact(question,data,active):
    """Answer narrow inventory questions from the session facts before model generation."""
    import re
    q=' '.join(re.findall(r'[a-z0-9]+',question.lower()))
    q=re.sub(r'^(?:please |tell me |can you tell me )','',q)
    if q in ('who is addam','who am i','who do you work with','who is your owner','who do you work for','what is my name','who runs digital dropkick','who s addam','who is your human'):
        return 'Addam runs Digital Dropkick, LLC, a repair shop and managed IT service provider in Georgetown, Kentucky. I’m the local assistant on this system.'
    if q in ('who are you','what are you','where are you','where am i','where are we','what is your hardware','what hardware do you have','what hardware am i using','what cpu do you have','what models are available','how much ram do you have','how much memory do you have','what model are you','which model are you','what models do you have','what storage do you have','what system are you running on','what hardware are you running on','how much storage do you have','what is your context','what can you tell me about yourself'):
        return context(data,active)
    return None
