"""Live Lab desktop picker for the enrolled Acer."""
import signal
import threading
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk, Gdk, GLib, GdkPixbuf

def launch(lab):
    style=Gtk.CssProvider()
    style.load_from_data(('''
    window { background:#060d19; color:#f8f7ff; font:15px Sans; }
    #hero { background-image:linear-gradient(to right,rgba(9,13,31,0.94),rgba(9,13,31,0.18)),url("ART"); background-size:cover; background-position:center; }
    #title { font:bold 32px Sans; }
    #status { color:#a1f9dd; }
    #tag { color:#75efcc; font:bold 12px monospace; letter-spacing:2px; }
    #explain { color:#b6bfda; font:14px Sans; }
    button { border:1px solid #394266; background:#171e38; color:#f3f5ff; border-radius:9px; padding:9px 16px; box-shadow:none; text-shadow:none; }
    button:hover { background:#2c3658; }
    button:checked { border-color:#73d7ec; background:#163348; }
    #start { color:#071828; background:#8beaf4; font-weight:bold; }
    #start:hover { background:#affde9; }
    button:disabled,#start:disabled { opacity:.58; }
    button:focus { outline:2px solid #c7bcff; outline-offset:-3px; }
    ''').replace('ART',(lab.HERE/'banner.jpg').as_uri()).encode())
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win=Gtk.Window(title='FieldStation Live Lab')
    win.set_default_size(756,667)
    win.set_icon_from_file(str(lab.HERE/'orbit.png'))
    win.set_position(Gtk.WindowPosition.CENTER)
    def box(vertical=False,spacing=10):
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,spacing=spacing)
    def put(parent,child,stretch=False):
        parent.pack_start(child,stretch,stretch,0)
        return child
    def text(parent,s,name=''):
        o=Gtk.Label(label=s,xalign=0)
        if name:o.set_name(name)
        o.set_line_wrap(name=='status')
        o.set_max_width_chars(72)
        return put(parent,o)
    page=box(True,0)
    win.add(page)
    hero=put(page,box(True))
    hero.set_name('hero')
    heading=put(hero,box(False,14))
    heading.set_border_width(20)
    mark=GdkPixbuf.Pixbuf.new_from_file_at_scale(str(lab.HERE/'orbit.png'),54,54,True)
    put(heading,Gtk.Image.new_from_pixbuf(mark))
    group=put(heading,box(True,5))
    text(group,'DIGITAL DROPKICK   /   FIELDSTATION','tag')
    text(group,'Live Lab','title')
    text(group,'11 temporary systems  ·  Scroll to explore')
    main=put(page,box(True,14),True)
    main.set_border_width(22)
    controls=put(main,box(True,12),True)
    scroll=put(controls,Gtk.ScrolledWindow(),True)
    scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
    scroll.set_min_content_height(211)
    rows=box(True,6)
    scroll.add(rows)
    toggles=[]
    def selected(btn):
        if not btn.get_active() and not any(b.get_active() for b in toggles):
            btn.set_active(True)
        if btn.get_active():
            for b in toggles:
                if b!=btn:b.set_active(False)
    for i,(title,hint,_,size,_) in enumerate(lab.DISCS):
        b=put(rows,Gtk.ToggleButton())
        toggles.append(b)
        row=box()
        b.add(row)
        name=text(row,title)
        name.set_size_request(177,-1)
        text(row,hint,'explain')
        row.pack_end(Gtk.Label(label='%.1f GiB'%(size/2**30)),False,False,0)
        b.connect('toggled',selected)
    toggles[0].set_active(True)
    opts=put(controls,box(False,8))
    def spin(s,start,stop,val):
        text(opts,s)
        f=put(opts,Gtk.SpinButton.new_with_range(start,stop,1))
        f.set_value(val)
        return f
    ram=spin('RAM (GiB)',4,12,6)
    cpu=spin('CPU threads',2,6,4)
    available=lab.core.host_resources()['max_ram_mib']/1024
    text(opts,'  %.1f GiB host limit'%available,'explain')
    text(main,'Offline  ·  No hard disk or shared folders  ·  No audio device\nKeep the TUF connected. All changes are lost when you close the guest.','explain')
    status=text(main,'Ready. The image will be verified before boot.','status')
    actions=put(main,box())
    close=put(actions,Gtk.Button(label='Close'))
    start=put(actions,Gtk.Button(label='Launch temporary VM'),True)
    start.set_name('start')
    cancel=threading.Event()
    state={'active':False,'closing':False}
    def report(msg,done=False):
        status.set_text(msg)
        if done:
            state['active']=False
            if state['closing']:
                win.destroy()
                return False
            controls.set_sensitive(True)
            start.set_sensitive(True)
            close.set_label('Close')
            close.set_sensitive(True)
        elif msg.startswith('Running'):
            close.set_label('VM active')
            close.set_sensitive(False)
        return False
    def begin(*_):
        if state['active']:return
        n=next(i for i,b in enumerate(toggles) if b.get_active())
        args=(n,ram.get_value_as_int(),cpu.get_value_as_int())
        state['active']=True
        controls.set_sensitive(False)
        start.set_sensitive(False)
        cancel.clear()
        close.set_label('Cancel check')
        report('Checking the TUF and resources…')
        def work():
            try:msg=lab.run(*args,lambda msg:GLib.idle_add(report,msg),cancel)
            except (lab.core.FieldstationError,RuntimeError) as e:msg=str(e)
            except Exception:msg='Check drive connection, virtualization and desktop permissions.'
            GLib.idle_add(report,msg,True)
        threading.Thread(target=work).start()
    def leave(*_):
        if state['active']:
            if close.get_sensitive():
                cancel.set()
                close.set_sensitive(False)
            return True
        win.destroy()
        return True
    close.connect('clicked',leave)
    start.connect('clicked',begin)
    win.connect('delete-event',leave)
    win.connect('destroy',Gtk.main_quit)
    # Let verification unwind and release its own lock on a regular termination request.
    def stop_requested():
        state['closing']=True
        if state['active']:
            cancel.set()
        else:
            win.destroy()
        return True
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, stop_requested)
    win.show_all()
    Gtk.main()
