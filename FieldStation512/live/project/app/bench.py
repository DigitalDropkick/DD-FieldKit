#!/usr/bin/python3
"""Digital Dropkick FieldStation Live. No web server or remote code."""
import json,os,sys,threading,base64,subprocess,datetime as dt
from pathlib import Path
import gi
gi.require_version('Gtk','3.0')
gi.require_version('WebKit2','4.1')
from gi.repository import Gtk,GLib,WebKit2,Gdk
import probe,report,guides,identity
ROOT=Path(__file__).resolve().parent
ART=ROOT.parent/'art'
def build_page():
    page=(ROOT/'console.html').read_text()
    for name in ['banner.jpg','orbit.png']:
        page=page.replace('@@'+name+'@@',base64.b64encode((ART/name).read_bytes()).decode('ascii'))
    mode = 'Saved session' if 'ddk.saved' in Path('/proc/cmdline').read_text().split() else 'Temporary RAM'
    return page.replace('Live session', mode)
def snapshot_file(name):
    return 'FieldStation-'+name+'-'+dt.datetime.now().strftime('%Y%m%d-%H%M%S')+'.html'
class Desk:
    def __init__(self):
        self.exchange=('','','auto');self.current=None;self.before=None;self.busy=False;self.ready=False
        self.win=Gtk.Window(title='FieldStation Live  •  Digital Dropkick')
        self.win.set_default_size(1120,740)
        self.win.set_icon_from_file(str(ART/'orbit.png'))
        self.win.connect('destroy',lambda *a:Gtk.main_quit())
        self.win.connect('delete-event',self.closing)
        self.win.connect('key-press-event',self.key)
        ctx=WebKit2.WebContext.new_ephemeral()
        mgr=WebKit2.UserContentManager()
        mgr.register_script_message_handler('desk')
        mgr.connect('script-message-received::desk',self.handle)
        self.view=WebKit2.WebView(web_context=ctx,user_content_manager=mgr)
        self.view.set_background_color(Gdk.RGBA(.027,.04,.09,1))
        s=self.view.get_settings()
        s.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
        s.set_enable_developer_extras(False)
        s.set_enable_html5_local_storage(False)
        self.view.connect('context-menu',lambda *a:True)
        self.view.connect('decide-policy',self.policy)
        self.view.connect('load-changed',self.loaded)
        self.win.add(self.view);self.win.maximize();self.win.show_all()
        self.view.load_html(build_page(),'about:blank')
    def key(self,w,e):
        if e.keyval==Gdk.KEY_Escape:
            self.win.unfullscreen();self.send('stop',True)
        return False
    def policy(self,view,decision,kind):
        if kind==WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore();return True
        if kind==WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            if decision.get_navigation_action().get_request().get_uri()!='about:blank':
                decision.ignore();return True
        return False
    def closing(self,*args):
        if self.busy:self.send('notice','Wait until the current check finishes.');return True
        return False
    def loaded(self,view,event):
        if event==WebKit2.LoadEvent.FINISHED and not self.ready:
            self.ready=True
            self.send('guides',[{k:g[k] for k in ('platform','title','keywords','steps')} for g in guides.entries])
            self.worker('scan',None)
    def send(self,event,value):
        msg=json.dumps([event,value],allow_nan=False)
        self.view.evaluate_javascript('window.receive(...'+msg+')',-1,None,None,None,None)
    def update(self):
        work=Path('/mnt/FieldWork')
        self.send('data',dict(work=bool(work.is_mount() and os.access(work,os.W_OK)),scan=self.current,choices=probe.choices(),baseline=self.before,rows=report.metrics(self.current)))
    def finish(self,op,arg,val,error):
        self.busy=False
        if error:self.send('error',error)
        elif op=='ai':self.exchange=(arg['question'],val['text'],arg['model']);self.send('answer',val)
        else:
            if op=='scan':self.current=val
            if op=='smart':self.current['smart'][arg]=val
            if op=='internet':
                self.current['test']=val;self.current['net']=probe.network()
            self.update()
        self.send('busy','')
        return False
    def worker(self,op,arg):
        self.busy=True
        self.send('busy',op)
        def task():
            try:
                if op=='scan':val=probe.scan()
                elif op=='smart':val=probe.smart(arg)
                elif op=='internet':val=probe.online()
                elif op=='ai':val=probe.advise(arg,self.current)
                else:raise ValueError('Unknown request.')
                GLib.idle_add(self.finish,op,arg,val,None)
            except ValueError as e:GLib.idle_add(self.finish,op,arg,None,str(e)[:150])
            except Exception:GLib.idle_add(self.finish,op,arg,None,'The check could not finish. Try again or use the offline guides.')
        threading.Thread(target=task,daemon=True).start()
    def choose(self,save):
        d=Gtk.FileChooserDialog(title='Save a new report' if save else 'Choose a previous FieldStation report',transient_for=self.win,
            action=Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN)
        d.add_buttons('Cancel',Gtk.ResponseType.CANCEL,'Save' if save else 'Load',Gtk.ResponseType.OK)
        if Path('/mnt/FieldWork').is_mount() and os.access('/mnt/FieldWork',os.W_OK):d.set_current_folder('/mnt/FieldWork')
        if save:d.set_current_name(snapshot_file('comparison' if self.before else 'inspection'))
        filt=Gtk.FileFilter();filt.set_name('FieldStation HTML');filt.add_pattern('*.html');d.add_filter(filt)
        d.set_local_only(True)
        try:
            if d.run()!=Gtk.ResponseType.OK:return
            path=Path(d.get_filename())
            if save:
                if path.suffix.lower()!='.html':path=Path(str(path)+'.html')
                report.save(path,report.render(self.before,report.metrics(self.current)))
                self.send('notice','Saved a new HTML report. Verify the copy before shutdown.')
            else:
                if path.is_symlink() or not path.is_file() or path.stat().st_size>1024**2:raise ValueError('Choose a small, regular report file.')
                with path.open('rb') as f:self.before=report.load(f.read(1024**2+1))
                self.update();self.send('notice','Previous measurements loaded. Confirm the same PC and drives.')
        finally:d.destroy()
    def handle(self,manager,result):
        try:
            raw=result.get_js_value().to_string()
            if len(raw)>4096:return
            op,arg=json.loads(raw)
            if op=='display':
                if arg is True:self.win.fullscreen()
                else:self.win.unfullscreen()
                return
            if self.busy:return
            if not self.current and op!='scan':return
            if op=='choices':self.send('choices',probe.choices())
            elif op in ('internet','smart','ai','scan'):self.worker(op,arg)
            elif op in ('load','save'):self.choose(op=='save')
            elif op=='pin':
                self.before=report.metrics(self.current);self.update();self.send('notice','Before readings held in RAM. Export to keep them across boots.')
            elif op=='clear':self.before=None;self.update()
            elif op=='identity':identity.edit(self.win,self.current,*self.exchange)
            elif op=='forget':self.exchange=('','','auto')
            elif op=='app':
                commands={'tailnet':['/usr/bin/xfce4-terminal','--hold','--execute','/usr/local/bin/fieldstation-tailnet'],'terminal':['/usr/bin/xfce4-terminal'],'files':['/usr/bin/thunar'],'network':['/usr/bin/nm-connection-editor'],
                          'disk':['/usr/bin/gsmartcontrol-root'],'partitions':['/usr/sbin/gparted']}
                if arg in commands:
                    subprocess.Popen(commands[arg],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            elif op=='close':self.win.close()
        except FileExistsError:self.send('error','That file already exists. Use another name to keep both reports.')
        except ValueError:self.send('error','Choose an intact FieldStation report from the same machine.')
        except Exception:self.send('error','This action is unavailable. Check the destination or open the application menu.')
def main():
    Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme',True)
    desk=Desk()
    Gtk.main()
if __name__=='__main__':main()
