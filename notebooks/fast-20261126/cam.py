'''IR Top image <-> bed, from run 14's clad outline left on the paper (X 38.8-110.1, Y 18.2-121), +-3 mm.'''
import cv2
import numpy as np

IMG = np.float32([[909, 362], [1195, 353], [913, 567], [1198, 561]])
BED = np.float32([[110.1, 121], [110.1, 18.2], [38.8, 121], [38.8, 18.2]])
H = cv2.getPerspectiveTransform(BED, IMG)


def to_img(xy):
    return cv2.perspectiveTransform(np.float32(xy).reshape(-1, 1, 2), H).reshape(-1, 2)


def grid(src, dst, crop=(220, 760, 640, 1360), scale=1.6, extra=()):
    im = cv2.imread(src)
    for x in range(0, 141, 10):
        cv2.polylines(im, [to_img([(x, y) for y in (-5, 180)]).astype(np.int32)], False,
                      (0, 0, 255) if x % 50 == 0 else (0, 200, 255), 1)
        cv2.putText(im, f'X{x}', tuple(int(v) for v in to_img([(x, -8)])[0]), 0, 0.35, (0, 200, 255), 1)
    for y in range(0, 181, 10):
        cv2.polylines(im, [to_img([(x, y) for x in (-5, 140)]).astype(np.int32)], False,
                      (0, 0, 255) if y % 50 == 0 else (255, 200, 0), 1)
        cv2.putText(im, f'{y}', tuple(int(v) for v in to_img([(-4, y)])[0]), 0, 0.35, (255, 200, 0), 1)
    for pts, col in extra:
        cv2.polylines(im, [to_img(pts).astype(np.int32)], True, col, 1)
    r0, r1, c0, c1 = crop
    cv2.imwrite(dst, cv2.resize(im[r0:r1, c0:c1], None, fx=scale, fy=scale))


if __name__ == '__main__':
    import sys
    grid(sys.argv[1], sys.argv[2])
