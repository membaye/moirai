#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Plant one bug at a time in the kernel or the trace memory and check that lockstep notices.

    python3 tools/mutate.py [how many] [seed] [lockstep cases per bug]
"""
import re, random, subprocess, sys, os, shutil, tempfile
root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
RULES = [(r' & ', ' | '), (r' \| ', ' & '), (r' == ', ' != '), (r' != ', ' == '), (r'~(?=[a-z(])', ''),
         (r" \+ 16'd1", " + 16'd2"), (r' < ', ' <= '), (r' <= lag', ' < lag'), (r' \^ ', ' | '), (r" - 5'd1", " - 5'd0"),
         (r"1'b0(?=;)", "1'b1"), (r"1'b1(?=;)", "1'b0"), (r' > ', ' >= '), (r" \+ 1'b1", " + 1'b0")]
sites = []
for name, mark in (('moirai_core.v', '// ---------------------------------------------------------------- decode'),
                   ('moirai_tape.v', '  // ---------------------------------------------------------------- sources')):
    src = open(f'{root}/src/{name}').read(); start = src.index(mark)
    for a, b in RULES:
        for m in re.finditer(a, src):
            line = src[src.rfind('\n', 0, m.start())+1:src.find('\n', m.start())]
            if m.start() > start and '//' not in src[src.rfind('\n', 0, m.start())+1:m.start()] and 'for (' not in line \
               and 'input ' not in line and 'output ' not in line:
                sites.append((name, m.start(), m.end(), b))
random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1).shuffle(sites)
n = int(sys.argv[1]) if len(sys.argv) > 1 else 30
cases = sys.argv[3] if len(sys.argv) > 3 else '1500'
caught = 0; alive = []
for name, a, e, b in sites[:n]:
    src = open(f'{root}/src/{name}').read(); d = tempfile.mkdtemp()
    for x in ('src', 'sim', 'tools'): shutil.copytree(f'{root}/{x}', f'{d}/{x}', ignore=shutil.ignore_patterns('obj', '__pycache__'))
    open(f'{d}/src/{name}', 'w').write(src[:a] + b + src[e:])
    subprocess.run(['sed', '-i', 's/-O3 -CFLAGS -O2/-CFLAGS -O0/', f'{d}/sim/build.sh'])
    r = subprocess.run(['sh', f'{d}/sim/build.sh'], capture_output=True)
    if r.returncode: caught += 1; shutil.rmtree(d); continue
    try: r = subprocess.run([sys.executable, f'{d}/tools/lockstep.py', cases, 'm'], capture_output=True, text=True, timeout=400); ok = r.returncode != 0
    except subprocess.TimeoutExpired: ok = True
    ln = src.count('\n', 0, a) + 1
    if ok: caught += 1
    else:
        alive.append(f'{name} line {ln}: {src[src.rfind(chr(10),0,a)+1:src.find(chr(10),a)].strip()[:90]}   [{src[a:e].strip()} -> {b.strip()}]')
        print('MISSED', alive[-1], flush=True)
    shutil.rmtree(d)
    print(f'{caught}/{caught + len(alive)}', flush=True)
print(f'{caught}/{min(n, len(sites))} caught ({len(sites)} sites)'); print('\n'.join(alive))
