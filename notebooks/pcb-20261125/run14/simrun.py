# The whole live run on the fake Klipper (plot/livesim.py), timed: moves at their feeds, G4s, probes at
# 2 mm/s, guarded moves at their F, Live's sleeps, and a Moonraker round trip per request (LAT).
import io, json, math, pickle, sys, time
sys.path.insert(0, '/home/noop/repo/limn')
from plot import live as lv
from plot.live import Live, Settings
from plot.livesim import Sim, grid_mesh

LAT, ACC, PROBE_V = float(sys.argv[3]), float(sys.argv[4]), 2.0


class Timed(Sim):
    t = 0.0
    reqs = 0

    def run(self, script):
        self.t += LAT
        self.reqs += 1
        for line in script.splitlines():
            if line.startswith('G4 P'):
                self.t += float(line[4:]) / 1000
        return super().run(script)

    def move(self, a):
        start = list(self.g)
        super().move(a)
        d = math.dist(start, self.g)
        if d > 0:
            self.t += d / (self.feed / 60) + ACC

    def guarded(self, a):
        super().guarded(a)
        f = float(a.get('F', 300))
        self.t += self.last_guard['travel'] / (f / 60) + ACC

    def probe(self, pre='', args='', lift=0.0):
        top0 = None
        if pre:
            self.run(pre)
        x, y = self.g[:2]
        top0 = self.raw(x, y, self.g[2])
        hit = super().probe('', args, lift)
        self.t += LAT + max(0.0, top0 - hit) / PROBE_V + 0.1
        return hit

    def query(self, *a):
        self.t += LAT
        return super().query(*a) if hasattr(Sim, 'query') else {}


def surface(x, y):
    return 0.5 + 0.004 * (y - 70) + 0.3 * ((x - 75) / 40) ** 2


def main():
    steps, sset = sys.argv[1], json.loads(sys.argv[2])
    steps = pickle.load(open(steps, 'rb')) if steps.endswith('.pkl') else json.load(open(steps))
    s = Settings(**{k: v for k, v in sset.items() if k in {f.name for f in __import__("dataclasses").fields(Settings)}})
    sim = Timed(surface, grid_mesh(lambda x, y: 0.0), s, noise=0.02, stiff=30.0)
    log = io.StringIO()
    live = Live(sim, s, log=log)
    live.sleep = lambda sec: setattr(sim, 't', sim.t + sec)
    real_note = live.note
    def note(**kw):
        kw['st'] = round(sim.t, 3)
        return real_note(**kw)
    live.note = note
    t0 = time.time()
    live.plot(steps)
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    kinds = {}
    for n in notes:
        kinds[n['kind']] = kinds.get(n['kind'], 0) + 1
    deep = [d for *_, d in sim.drags]
    out = {'min': round(sim.t / 60, 1), 'reqs': sim.reqs, 'probes': sim.probes, 'kinds': kinds,
           'drags': len(deep), 'drag_max': round(max(deep), 3) if deep else 0,
           'drawn_depth_p': [round(sorted(d for *_, d in sim.drawn)[int(q * (len(sim.drawn) - 1))], 3) for q in (0.01, 0.5, 0.99)],
           'guards_tripped': sum(g['tripped'] for g in sim.guards), 'wall_s': round(time.time() - t0)}
    print(json.dumps(out))
    import statistics as stt
    gaps = {}
    for a, b in zip(notes, notes[1:]):
        gaps.setdefault(b['kind'], []).append(b['st'] - a['st'])
    ar = sum(sum(gaps.get(k, [])) for k in ('anchor', 'ride'))
    mesh = sum(sum(gaps.get(k, [])) for k in ('touch', 'seek', 'felt', 'retouch', 'early'))
    n_anchor = len(gaps.get('anchor', []))
    est = sim.t - ar + n_anchor * 5.44
    print(f'  calibrated: {est / 60:.1f} min (anchors {n_anchor} x 5.44 s = {n_anchor * 5.44 / 60:.1f} min, mesh {mesh / 60:.1f} min of it)')
    for k, v in sorted(gaps.items(), key=lambda kv: -sum(kv[1]))[:8]:
        print(f"  {k:8s} n={len(v):5d} sum={sum(v) / 60:6.1f} min med={stt.median(v):.2f}s")
    pickle.dump({'notes': notes, 'drags': sim.drags}, open(sys.argv[5] if len(sys.argv) > 5 else 'sim_out.pkl', 'wb'))


if __name__ == '__main__':
    main()
