#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Apply one entry of flow/variants.json to src/config.json, for a layout experiment.

    python3 flow/variant.py NAME        rewrites src/config.json in the working copy
    python3 flow/variant.py --list      names, one per line
    python3 flow/variant.py --matrix [all | default | NAMES]   names as a JSON list, for a workflow matrix

Meant for CI checkouts: the rewritten file loses its comments, so do not commit it.
"""
import json, os, sys

here = os.path.dirname(os.path.abspath(__file__))
V = json.load(open(os.path.join(here, 'variants.json')))
# What the sweep runs on every push: the ways back to more threads than the checked-in layout has.
DEFAULT = ['t16', 't14', 't16fan', 't16pad', 't16hold', 't16lean', 't16m3']


def main(a):
    if not a or a[0] == '--list':
        for n, v in V.items(): print(f"{n:8} {v.get('note', '')}")
        return 0
    if a[0] == '--matrix':
        want = [x for x in (a[1] if len(a) > 1 else 'default').replace(',', ' ').split() if x]
        names = list(V) if want == ['all'] else DEFAULT if want in ([], ['default']) else want
        bad = [n for n in names if n not in V]
        if bad: sys.exit(f'unknown variant(s): {" ".join(bad)}; known: {" ".join(V)}')
        print(json.dumps(names)); return 0
    name = a[0]
    if name not in V: sys.exit(f'unknown variant {name}; known: {" ".join(V)}')
    path = os.path.join(here, '..', 'src', 'config.json')
    cfg = json.load(open(path))               # repeated "//" comment keys collapse to one; that is fine here
    cfg.pop('//', None)
    v = V[name]
    cfg.update(v.get('config', {}))
    if v.get('defines'): cfg['VERILOG_DEFINES'] = list(cfg.get('VERILOG_DEFINES', [])) + v['defines']
    json.dump(cfg, open(path, 'w'), indent=2)
    print(f"variant {name}: {v.get('note', '')}")
    for key in sorted(set(v.get('config', {})) | ({'VERILOG_DEFINES'} if v.get('defines') else set())):
        print(f'  {key} = {json.dumps(cfg[key])}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
