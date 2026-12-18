import os,sys,json,subprocess,time
from pathlib import Path
sys.path.insert(0,'project/app')
import bench,probe,report
from bench import Gtk,GLib
probe.MODEL_DIR=Path('work/models').resolve()
sample={'time':'2026-12-18T02:00:00+00:00','machine':'Bench laptop','cpu':'4-core processor','firmware':'UEFI','memory':{'MemTotal':15.8,'MemAvailable':12.9},'threads':8,'battery':[dict(name='BAT0',state='Charging',charge=64,cycles=202,capacity=86)],'temps':[{'name':'CPU','c':54,'limit':93}], 'gpu':['Example graphics'],'net':dict(route4=False,route6=False,adapters=[],resolver=False),'smart':{},'test':None,'disks':[dict(model='Test NVMe',device='nvme0n1',usb=False,gb=512,readonly=False,kind='SSD')]}
if __name__=='__main__':
 Path('logs').mkdir(exist_ok=True)
 probe.scan=lambda:sample
 probe.memory=lambda:sample['memory']
 d=bench.Desk()
 steps=['overview','storage','power','network','tools','book','ai','report']
 seen=[];captured=[]
 def check():
  if not d.ready or d.busy:return True
  if not steps:Gtk.main_quit();return False
  v=steps.pop(0)
  def done(view,task):
   try:
    h=view.evaluate_javascript_finish(task).to_string()
    print(v,h[:54],flush=True)
    assert h and 'undefined' not in h
    seen.append(v)
   except Exception as e:print(str(e)[:120]);Gtk.main_quit()
  d.view.evaluate_javascript("go('"+v+"');document.querySelector('#content h1').textContent",-1,None,None,None,done)
  def snap():
   if v in ['overview','ai']:
    from gi.repository import Gdk
    from PIL import Image
    w=d.win.get_window()
    p=Gdk.pixbuf_get_from_window(w,0,0,w.get_width(),w.get_height())
    mode='RGBA' if p.get_has_alpha() else 'RGB'
    rgb=Image.frombytes(mode,(p.get_width(),p.get_height()),p.get_pixels(),'raw',mode,p.get_rowstride())
    rgb.convert('RGB').save('logs/'+v+'.jpg')
    captured.append(v)
   return False
  GLib.timeout_add(310,snap)
  return True
 GLib.timeout_add(730,check);GLib.timeout_add_seconds(19,lambda:Gtk.main_quit());Gtk.main()
 assert len(seen)==8 and captured==['overview','ai']
