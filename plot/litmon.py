# Limn plot - LIT's samples outside Klipper: a client of Klipper's API socket (on the Pi) that subscribes to
# limn/dump_lit (the ext's 600/s raw samples, each with where the toolhead was) and writes them as JSONL,
# with a line a second. Klipper only serves the samples: whatever reads them here can't stall it.
# python -m plot.litmon [--sock ~/printer_data/comms/klippy.sock] [--out lit.jsonl] [--seconds 0]
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
import argparse
import json
import os
import socket
import statistics
import sys
import time

ETX = b'\x03'


def frames(sock):
    '''Klipper's API messages (JSON, each ended by 0x03).'''
    buf = b''
    while True:
        data = sock.recv(65536)
        if not data:
            return
        buf += data
        while ETX in buf:
            msg, buf = buf.split(ETX, 1)
            if msg:
                yield json.loads(msg)


def subscribe(path):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(os.path.expanduser(path))
    req = {'id': 1, 'method': 'limn/dump_lit', 'params': {'sensor': 'lit', 'response_template': {'q': 'lit'}}}
    sock.sendall(json.dumps(req).encode() + ETX)
    return sock


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--sock', default='~/printer_data/comms/klippy.sock')
    ap.add_argument('--out', help='JSONL file (a header line, then one row per sample)')
    ap.add_argument('--seconds', type=float, default=0.0, help='stop after this long (0: until ^C)')
    a = ap.parse_args(argv)
    sock = subscribe(a.sock)
    out = open(a.out, 'w') if a.out else None
    t0 = last = time.monotonic()
    window = []
    try:
        for msg in frames(sock):
            if msg.get('id') == 1:
                if 'error' in msg:
                    sys.exit(f"limn/dump_lit: {msg['error']}")
                if out:
                    out.write(json.dumps({'started': time.time(), **msg.get('result', {})}) + '\n')
                continue
            if msg.get('q') != 'lit':
                continue
            rows = msg['params']['data']
            window += rows
            if out:
                out.writelines(json.dumps(r) + '\n' for r in rows)
            now = time.monotonic()
            if now - last >= 1.0:
                g = [r[1] for r in window]
                print(f"{now - t0:7.1f} s  {len(window) / (now - last):5.0f}/s  g {min(g):7.2f} {statistics.fmean(g):7.2f} "
                      f"{max(g):7.2f}  z {window[-1][6]}", flush=True)
                window, last = [], now
            if a.seconds and now - t0 >= a.seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        sock.close()
        if out:
            out.close()


if __name__ == '__main__':
    main()
