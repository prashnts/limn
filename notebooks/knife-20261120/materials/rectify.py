# The user's photo IMG_7713 (the materials sheet on the A5 frame) onto machine mm: a homography from
# plot_three's marks (xy-20261119b: crosses at X12 and X120, its lines' X72 ends; the frame's corners
# disagreed by 5-7 mm), an 8 px/mm image with a 10 mm grid. python rectify.py photo out.png
import sys

import cv2
import numpy as np

S = 2.58                                   # display px (the 1659 wide view) -> photo px
PAIRS = [((1110.2, 829.5), (12, 70)), ((1110.2, 911.6), (12, 79)), ((1116.8, 1231.0), (12, 115)),
         ((1117.6, 1312.4), (12, 124)), ((1118.8, 1391.9), (12, 133)), ((1119.9, 1473.3), (12, 142)),
         ((151.5, 934.7), (120, 80)), ((153.0, 1010.0), (120, 89)),                    # the X120 crosses
         ((582.5, 1149.6), (72, 105)), ((584.0, 1183.0), (72, 109)), ((584.0, 1219.0), (72, 113))]
PX = 8.0                                   # out px per mm, X -10..150, Y -10..200


def H():
    src = np.float32([(u * S, v * S) for (u, v), _ in PAIRS])
    dst = np.float32([((x + 10) * PX, (y + 10) * PX) for _, (x, y) in PAIRS])
    return cv2.findHomography(src, dst)[0]


if __name__ == '__main__':
    img = cv2.imread(sys.argv[1])
    out = cv2.warpPerspective(img, H(), (int(160 * PX), int(210 * PX)))
    for v in range(-10, 151, 10):
        cv2.line(out, (int((v + 10) * PX), 0), (int((v + 10) * PX), out.shape[0]), (255, 0, 255), 1)
        cv2.putText(out, str(v), (int((v + 10) * PX) + 2, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 0, 255), 1)
    for v in range(-10, 201, 10):
        cv2.line(out, (0, int((v + 10) * PX)), (out.shape[1], int((v + 10) * PX)), (255, 0, 255), 1)
        cv2.putText(out, str(v), (2, int((v + 10) * PX) - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 0, 255), 1)
    cv2.imwrite(sys.argv[2], out)
