# an averaged IR Top frame (n frames, a still scene): less noise for sub-pixel fits. shot.py OUT.png [n]
import sys
import time
import urllib.request

import cv2
import numpy as np

CAM = 'http://10.0.1.204/webcam4/?action=snapshot'


def grab():
    with urllib.request.urlopen(CAM, timeout=10) as r:
        return cv2.imdecode(np.frombuffer(r.read(), np.uint8), cv2.IMREAD_COLOR).astype(np.float32)


if __name__ == '__main__':
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    grab()
    acc = None
    for _ in range(n):
        f = grab()
        acc = f if acc is None else acc + f
        time.sleep(0.15)
    cv2.imwrite(sys.argv[1], np.clip(acc / n, 0, 255).astype(np.uint8))
    print('saved', sys.argv[1])
