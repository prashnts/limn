# offline: the run's live steps from a copy of the plot data (same code as the server)
import json, pickle, sys
sys.path.insert(0, '/home/noop/repo/limn')
from plot.server import Workspace
from plot import live as lv
if __name__ != "__main__":
    raise SystemExit
ws = Workspace(sys.argv[1])
ws.fetch_tags()
ws.sliced()
steps = lv.job_steps(ws.result, program=ws.job.program)
pickle.dump(steps, open(sys.argv[2], 'wb'))
print(len(steps), "steps")
for st in steps:
    print({k: v for k, v in st.items() if k not in ('paths',) and not isinstance(v, (list, dict)) or k in ('purge',)}, len(st.get('paths') or []))
