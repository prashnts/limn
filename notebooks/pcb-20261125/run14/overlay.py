import cv2, numpy as np, sys
im = cv2.imread(sys.argv[1]); H = np.load('H.npy'); Hi = np.linalg.inv(H)
def px(X, Y): return tuple(int(v) for v in cv2.perspectiveTransform(np.array([[[X, Y]]], np.float32), Hi)[0, 0])
for X in range(0, 141, 10):
    cv2.line(im, px(X, -7.88), px(X, 195), (255, 0, 0) if X % 50 else (0, 0, 255), 2)
for Y in range(0, 196, 10):
    cv2.line(im, px(-0.62, Y), px(140.38, Y), (255, 0, 0) if Y % 50 else (0, 0, 255), 2)
r = (82.48, 151.42, 140.38, 195.12)
cv2.rectangle(im, px(r[0], r[1]), px(r[2], r[3]), (0, 255, 0), 4)
cv2.imwrite(sys.argv[2], cv2.resize(im, (im.shape[1] // 2, im.shape[0] // 2)))
