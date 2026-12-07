# limn sim: play a dock run (dock.trace's JSON) on the stage in FreeCAD's GUI. Open limn-stage.FCStd, then
# Macro > Macros... > this file (or paste it in the Python console); pick the run's JSON. The Machine sheet's
# X, Y, Z, Key and Carried follow the frames (Key: the key's turn from the STEP pose, which is its unlock end).
# The tool's own small moves on the head (sag, tilt) aren't shown: see the sim's viewer for those.
import json

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

UNLOCK_END_DEG = -2.5           # dock.params key.unlock_end_deg: the STEP pose


def play(path, fps=20.0):
    doc = App.ActiveDocument
    sheet = doc.getObject('Machine')
    run = json.load(open(path))
    frames = run['frames']
    holder = run['holder']
    state = {'i': 0}
    timer = QtCore.QTimer()

    def tick():
        i = state['i']
        if i >= len(frames):
            timer.stop()
            App.Console.PrintMessage(f"[replay] {run['flow']} {run['act']}: {run['verdict']}\n")
            return
        f = frames[i]
        sheet.set('X', str(f['x']))
        sheet.set('Y', str(f['y']))
        sheet.set('Z', str(f['z']))
        sheet.set('Key', str(f['key_deg'] - UNLOCK_END_DEG))
        sheet.set('Carried', str(holder if f['on_head'] else 0))
        doc.recompute()
        Gui.updateGui()
        state['i'] = i + 1

    timer.timeout.connect(tick)
    timer.start(int(1000 / fps))
    play.timer = timer          # keep it alive


# desktop.sh passes the run in SIM_REPLAY; else ask for it
import os
path = os.environ.get('SIM_REPLAY') or QtGui.QFileDialog.getOpenFileName(None, 'A dock run (dock.trace JSON)', '',
                                                                          'JSON (*.json)')[0]
if path:
    play(path)
