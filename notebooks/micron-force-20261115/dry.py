# Dry run of holder 43 (Micron 005): DOCK + UNDOCK, no plotting, the cell's peak recorded.
import sys, threading, time
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc, lit

peaks, stop = [], threading.Event()


def watch():
    while not stop.is_set():
        s = lit(); peaks.append((time.time(), s['grams'] or 0)); time.sleep(0.05)


gc('G28')
t = threading.Thread(target=watch, daemon=True); t.start()
gc('LIT_LOG START=1 NAME=dry-t43')
try:
    gc('DOCK T=43 HOME=1')
    print('docked, peak', max(g for _, g in peaks), flush=True)
    n = len(peaks)
    gc('G90\nG1 Z8 F600\nM400')
    gc('UNDOCK')
    print('undocked, peak', max(g for _, g in peaks[n:]), flush=True)
finally:
    stop.set(); gc('LIT_LOG START=0')
