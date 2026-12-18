from testdesk import *
probe.ROOT=Path('work/qa').resolve()
probe.ROOT.mkdir(exist_ok=True)
cpu=probe.ROOT/'cpu'
if not cpu.exists():cpu.symlink_to(Path('work/llama/llama-b13435').resolve())
for free,threads,expected in [(1.2,2,None),(2,4,'0.6B'),(3.35,4,'1.7B'),(8,4,'4B'),(9,6,'8B'),(20,1,'0.6B')]:
 assert probe.choices(free,threads)['recommended']==expected
print('6 profiles passed',flush=True)
for opt in probe.MODELS:
 t=time.monotonic()
 result=probe.advise({'question':'What should I check first for a loose monitor cable? Please answer in one short sentence.','model':opt['id']},sample)
 print(result['model'],round(time.monotonic()-t,1),len(result['text']),result['text'][:80],flush=True)
