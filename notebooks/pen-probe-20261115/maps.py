import re, sys
out = []
for line in sys.stdin:
    m = re.match(r'(fill|stroke) (#[0-9a-f]{6})', line.strip())
    if not m:
        continue
    kind, c = m.groups()
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    out += ['--map', f'{kind} {c}=' + ('T4' if lum < 0.25 else 'mask')]
print('\n'.join(out))
