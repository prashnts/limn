# Update a board from the schematic the way F8 would, keeping the layout: footprints whose part is gone
# from the sheet (or lost its footprint) are removed, new parts are added (at REF=x,y,rot, else in a
# row below the board), pad nets / values / paths / DNP follow the netlist. Parts already there don't move.
# Refuses to remove a part that has tracks on its pads. --dry prints what it would do.
#
#   /usr/bin/python3 tools/pcbsync.py hub|beam|limn [J952.6=99.06,63.5,90 ...] [--turn=R959] [--dry]
# (--turn: 180 degrees in place, so a two-pin part's routed pads swap nets with the schematic)
import sys
from pathlib import Path
import pcbnew
import mkboard

HERE = mkboard.HERE
SHEETS = {k: (v[0], v[1]) for k, v in mkboard.BOARDS.items()}
SHEETS['limn'] = ('Plot bed board', 'limn.kicad_pcb')


def same_pads(old, new):
    '''The same pad numbers at the same places (relative to the origin, unrotated): the tracks stay on them.'''
    def pads(fp):
        return sorted((p.GetNumber(), round(pcbnew.ToMM(p.GetFPRelativePosition().x), 3),
                       round(pcbnew.ToMM(p.GetFPRelativePosition().y), 3)) for p in fp.Pads() if p.GetNumber())
    return pads(old) == pads(new)


def main():
    args = sys.argv[1:]
    key, dry = args[0], '--dry' in args
    at = {}
    for a in args:
        if '=' in a and not a.startswith('--'):
            ref, xyr = a.split('=')
            at[ref] = tuple(float(v) for v in xyr.split(','))
    sheet, file = SHEETS[key]
    comps, pinnet = mkboard.netlist()
    want = {r: c for r, c in comps.items() if c['sheet'] == f'/{sheet}/' and c['fp']}
    board = pcbnew.LoadBoard(str(HERE / file))
    have = {fp.GetReference(): fp for fp in board.GetFootprints()}
    nets = {}

    def net(name):
        n = board.FindNet(name)
        if n is None:
            n = nets.get(name) or pcbnew.NETINFO_ITEM(board, name)
            if name not in nets:
                board.Add(n)
                nets[name] = n
        return n

    for r in [a.split('=')[1] for a in args if a.startswith('--turn=')]:
        fp = have[r]                                      # 180 degrees about its centre: the pads swap places
        print('turn', r)
        fp.SetOrientationDegrees((fp.GetOrientationDegrees() + 180) % 360)
    tracked = set()
    for t in board.GetTracks():
        for fp in have.values():
            for pad in fp.Pads():
                if pad.HitTest(t.GetStart()) or pad.HitTest(t.GetEnd()):
                    tracked.add(fp.GetReference())
    gone = sorted(r for r in have if r not in want)
    for r in gone:
        if r in tracked:
            sys.exit(f'{r} is gone from the sheet but has tracks: remove it by hand')
        print('remove', r, have[r].GetFPIDAsString())
        if not dry:
            board.Remove(have[r])

    box = board.GetBoardEdgesBoundingBox()
    x, y = pcbnew.ToMM(box.GetLeft()), pcbnew.ToMM(box.GetBottom()) + 5.08
    for r in sorted(r for r in want if r not in have):
        lib, name = want[r]['fp'].split(':')
        fp = pcbnew.FootprintLoad(mkboard.lib_path(lib), name)
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(r)
        px, py, rot = at.get(r, (x, y, 0))
        if r not in at:
            x += 10.16
        fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(px), pcbnew.FromMM(py)))
        fp.SetOrientationDegrees(rot)
        print('add', r, want[r]['fp'], f'at {px:.2f},{py:.2f} rot {rot:g}')
        if not dry:
            board.Add(fp)
            have[r] = fp

    loaded, removed = {}, []
    for r, c in want.items():
        fp = have.get(r)
        if fp is None:
            continue
        lib, name = c['fp'].split(':')
        if fp.GetFPID().GetLibItemName() == name:
            fp.SetFPID(pcbnew.LIB_ID(lib, name))          # old boards: an empty library nickname
        elif r in tracked and not same_pads(fp, loaded.setdefault(c['fp'], pcbnew.FootprintLoad(mkboard.lib_path(lib), name))):
            print(f'{r}: footprint {fp.GetFPIDAsString()} on the board, {c["fp"]} in the sheet, tracked: swap it by hand')
        else:                                             # a new footprint in the old one's place (tracked: same pads)
            new = pcbnew.FootprintLoad(mkboard.lib_path(lib), name)
            new.SetFPID(pcbnew.LIB_ID(lib, name))
            new.SetReference(r)
            new.SetPosition(fp.GetPosition())
            print(f'{r}: footprint {fp.GetFPIDAsString()} -> {c["fp"]}, same place')
            board.Add(new)                                # on the board before Flip (off a board, Flip segfaults)
            if fp.IsFlipped():
                new.Flip(new.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
            new.SetOrientation(fp.GetOrientation())
            if dry:
                board.Remove(new)
            else:
                board.Remove(fp)
                removed.append(fp)                        # kept alive: pcbnew frees what Python drops
            fp = have[r] = new
        fp.SetValue(c['value'])
        fp.SetPath(pcbnew.KIID_PATH(c['path']))
        fp.SetDNP(c['dnp'])
        fp.SetExcludedFromBOM(c['no_bom'])
        for pad in fp.Pads():
            n = pinnet.get((r, pad.GetNumber()))
            if n and pad.GetNetname() != n:
                print(f'  {r}.{pad.GetNumber()}: {pad.GetNetname() or "-"} -> {n}')
                if not dry:
                    pad.SetNet(net(n))
    if not dry:
        board.Save(str(HERE / file))
        print('saved', file)


if __name__ == '__main__':
    main()
