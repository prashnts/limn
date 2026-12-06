# limn sim: the assembly tree of a Fusion STEP export, read from the file's text (no CAD kernel): which parts
# there are, where each instance sits (its placement in its parent), and the parent/child structure.
# python sim/step_tree.py <file.step> [--depth N] [--grep name]
import re
import sys
from collections import defaultdict

ENTITY = re.compile(r'#(\d+)\s*=\s*([A-Z_0-9]*)\s*\((.*)\)\s*$', re.S)


def entities(path):
    '''{id: (type, args text)} of the DATA section; complex entities ((A()B())) keep type ''.'''
    text = open(path, encoding='latin-1').read()
    data = text[text.index('DATA;') + 5:text.rindex('ENDSEC;')]
    out = {}
    for chunk in re.split(r';\s*\n(?=\s*#)', data):
        m = ENTITY.match(chunk.strip().rstrip(';'))
        if m:
            out[int(m.group(1))] = (m.group(2), m.group(3))
    return out


def refs(args):
    return [int(r) for r in re.findall(r'#(\d+)', args)]


def strings(args):
    return re.findall(r"'((?:[^']|'')*)'", args)


def tree(ents):
    '''-> products {pd: name}, children {parent pd: [(nauo id, child pd, instance name)]}, roots [pd]'''
    product = {i: strings(a)[0] for i, (t, a) in ents.items() if t == 'PRODUCT'}
    formation = {i: refs(a)[0] for i, (t, a) in ents.items() if t.startswith('PRODUCT_DEFINITION_FORMATION')}
    pd_name = {}
    for i, (t, a) in ents.items():
        if t == 'PRODUCT_DEFINITION':
            pdf = refs(a)[0]
            pd_name[i] = product.get(formation.get(pdf), '?')
    children, child_pds = defaultdict(list), set()
    for i, (t, a) in ents.items():
        if t == 'NEXT_ASSEMBLY_USAGE_OCCURRENCE':
            parent, child = refs(a)[:2]
            children[parent].append((i, child, strings(a)[1] if len(strings(a)) > 1 else ''))
            child_pds.add(child)
    roots = [pd for pd in pd_name if pd not in child_pds and pd in children]
    return pd_name, children, roots


def walk(pd_name, children, pd, depth=0, max_depth=99, grep=None, out=None):
    out = [] if out is None else out
    for nauo, child, inst in children.get(pd, []):
        name = pd_name.get(child, '?')
        out.append((depth, name, inst, len(children.get(child, []))))
        if depth + 1 < max_depth:
            walk(pd_name, children, child, depth + 1, max_depth, grep, out)
    return out


if __name__ == '__main__':
    args = sys.argv[1:]
    depth = int(args[args.index('--depth') + 1]) if '--depth' in args else 99
    grep = args[args.index('--grep') + 1].lower() if '--grep' in args else None
    ents = entities(args[0])
    pd_name, children, roots = tree(ents)
    print(f'{len(ents)} entities, {len(pd_name)} products, roots: {[pd_name[r] for r in roots]}')
    for r in roots:
        for d, name, inst, n in walk(pd_name, children, r, max_depth=depth):
            if not grep or grep in name.lower() or grep in inst.lower():
                print('  ' * d + f'{name}' + (f'  [{n} children]' if n else ''))
