# Christmas cards 2026-12-05: where a printed half really lies on the A5 frame. The empty head goes over the
# card sheet's 4 ArUco marks (cards.MARKS, ids 40-43, machine mm when the paper sits as the template says), the
# tool camera finds each (plot.sheet_bed.Finder, the Sheet tab's), and an affine fit maps the template's machine
# mm onto the bed's: plot_cards.py sends every stroke through it.
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261205/register.py   (moves the printer: empty head, Z8)
# -> out/register/<stamp>/fit.json + the pictures
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cards  # noqa: E402
from plot import sheet_bed as B  # noqa: E402

MOONRAKER = 'https://limn.nb.malow.im'
TOOLCAM = 'http://localhost:4221'       # this PC's limn_web, which reaches the Pi's camera (LIMN_TOOLCAM)


class CardFinder(B.Finder):
    '''the Sheet tab's finder over the card marks: page = bed = the template's machine mm'''

    def __init__(self, keep):
        self.mr, self.tc, self.keep = MOONRAKER, TOOLCAM, keep
        self.marks = [dict(id=i, page=list(p), bed=list(p)) for i, p in cards.MARKS.items()]
        self.state = dict(done=False, error=None, i=0, n=len(self.marks), marks=self.marks, fit=None, started=time.time())


def find():
    keep = cards.OUT / 'register' / time.strftime('%Y%m%d-%H%M%S')
    f = CardFinder(keep)
    f._run()                                # in this thread: the moves, the pictures, the fit
    keep.mkdir(parents=True, exist_ok=True)
    (keep / 'fit.json').write_text(json.dumps(f.state, indent=1, default=str))
    return f.state, keep


def latest():
    runs = sorted((cards.OUT / 'register').glob('*/fit.json'))
    st = json.loads(runs[-1].read_text()) if runs else None
    return st if st and st.get('fit') else None


if __name__ == '__main__':
    st, keep = find()
    for m in st['marks']:
        print(m['id'], 'expected', m['bed'], 'found', m.get('found'), 'off', m.get('off'), 'seen', m.get('seen'))
    print('fit', st.get('fit'), 'error', st.get('error'), '->', keep)
