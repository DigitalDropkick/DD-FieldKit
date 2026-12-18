from pathlib import Path
import gi,sys
gi.require_version('Gtk','3.0')
gi.require_version('WebKit2','4.1')
from gi.repository import Gtk,GLib,WebKit2
test=Path('flight.cjs').read_text().split("const check=await page.evaluate(()=>{")[1].split('\n })')[0]
program="(()=>{"+test+"})().join(' | ')"
w=Gtk.Window();v=WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
w.add(v);w.set_default_size(1250,820)
passed=[]
def done(view,task):
 try:
  result=view.evaluate_javascript_finish(task).to_string()
  print('WebKitGTK',result,flush=True)
  assert 'Missed' in result and 'Soft landing' in result
  passed.append(True)
 finally:Gtk.main_quit()
def load(view,event):
 if event==WebKit2.LoadEvent.FINISHED:
  view.evaluate_javascript(program,-1,None,None,None,done)
v.connect('load-changed',load)
v.load_uri(Path(sys.argv[1] if len(sys.argv)>1 else 'bundle/NIGHT-SHIFT.html').resolve().as_uri())
w.show_all();GLib.timeout_add_seconds(12,Gtk.main_quit);Gtk.main()
assert passed
