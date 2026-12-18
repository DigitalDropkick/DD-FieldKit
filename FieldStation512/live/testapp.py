from testdesk import *
from unittest import TestCase,main
from unittest.mock import patch
import tempfile,identity
class BenchChecks(TestCase):
 def setUp(self):
  # This suite exercises selection and deterministic context, never inference.
  tmp=tempfile.TemporaryDirectory()
  self.addCleanup(tmp.cleanup)
  here=Path(tmp.name)
  models=[dict(m,size=1) for m in probe.MODELS]
  for m in models:(here/m['file']).write_bytes(b'x')
  for context in (patch.object(probe,'MODEL_DIR',here),patch.object(probe,'MODELS',models),
                  patch.object(probe,'memory',lambda:{'MemAvailable':16}),
                  patch.object(identity,'WORK',here/'unmounted')):
   context.start()
   self.addCleanup(context.stop)
 def test_missing_models(self):
  with patch.object(probe,'MODEL_DIR',probe.MODEL_DIR/'missing'):
   self.assertIsNone(probe.choices(64,12)['recommended'])
 def test_smart(self):
  for data,expected in [({},'Unavailable'),({'smart_status':{'passed':False}},'Failed'),({'smart_status':{'passed':True},'nvme_smart_health_information_log':{'media_errors':1}},'Review'),({'smart_status':{'passed':True}},'Passed'),({'smart_status':{'passed':True},'smartctl':{'exit_status':1}},'Unavailable')]:
   self.assertEqual(probe.smart_summary(data)['health'],expected)
  with self.assertRaises(ValueError):probe.smart('../../x')
 def test_report(self):
  m=report.metrics(sample);m['Hardware']='<img src=x onerror=1>'
  txt=report.render({},m);self.assertNotIn('<img src=x',txt)
  self.assertEqual(report.load(txt.encode()),m)
  with self.assertRaises(ValueError):report.load(b'bad')
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'a.html';report.save(p,txt)
   with self.assertRaises(FileExistsError):report.save(p,txt)
 def test_profiles(self):
  for ram,cpu,want in [(1,2,None),(2,2,'0.6B'),(3.4,2,'1.7B'),(10,4,'4B'),(9,6,'8B')]:
   self.assertEqual(probe.choices(ram,cpu)['recommended'],want)
  with patch.object(probe,'memory',lambda:{'MemAvailable':1}):
   with self.assertRaises(ValueError):probe.advise(dict(model='8B',question='test'),sample)
 def test_context(self):
  with tempfile.TemporaryDirectory() as t,patch.dict(os.environ,HOME=t):
   u=dict(sample,platform='Ubuntu');l=dict(sample)
   identity.save(l,'','First preferences')
   self.assertEqual(identity.read(u),'')
   with self.assertRaises(ValueError):identity.save(l,'','unintended overwrite')
   identity.save(u,'','Other notes')
   self.assertEqual(identity.read(l),'First preferences')
   identity.save(l,'First preferences','')
   self.assertEqual(identity.read(u),'Other notes')
   for k in ['0.6B','1.7B','4B','8B']:
    self.assertIn('Addam runs',probe.advise(dict(question='Who is Addam?',model=k),l)['text'])
    self.assertIn('120 GiB',probe.advise(dict(question='Where are you?',model=k),u)['text'])
    self.assertIn(k,probe.advise(dict(question='What model are you?',model=k),u)['text'])
if __name__=='__main__':main()
