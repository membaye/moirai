#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Hand-planted bugs in the family logic (fork, cut, usurp, join, end), one at a time.

    python3 tools/planted.py [lockstep cases per bug] [jobs]

tools/mutate.py plants random one-token changes anywhere.  This list is aimed: each entry undoes one
decision in the part of the kernel where one instruction changes what other threads wait for.  The
first two are the bug that reached CI on 25 December, split into its halves.  Prints, for each, the
first random program that exposed it.
"""
import os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
F = 'moirai_core.v'
BUGS = [
 ('an end that also forks still wakes the joiner',        "other = do_spin & any_free;", "other = 1'b0;"),
 ('an end that also cuts counts the threads it cut',      " && !victims[k] && anc[k][a]", " && anc[k][a]"),
 ('a join that also forks does not see the child',        "(desc == {NT{1'b0}} & ~(do_spin & any_free))", "(desc == {NT{1'b0}})"),
 ('a join that also cuts still sees the cut children',    " | (op == O_CUT & ~ir[16]);", ";"),
 # Cannot change behaviour: a joiner always has a live descendant, so one that is left with none by an
 # instruction of a thread that is not its descendant has just been cut by that thread, and the cut wins.
 ('an end wakes joiners that are not its ancestors (no effect expected)', "jwake[a] = isjoin[a] & anc[xth][a] & ~other;", "jwake[a] = isjoin[a] & ~other;"),
 ('a woken joiner takes the physical time',               "S_JOIN: if (ended & jwake[i]) begin st[i] <= S_READY; tm[i] <= xt; end",
                                                          "S_JOIN: if (ended & jwake[i]) begin st[i] <= S_READY; tm[i] <= now; end"),
 ('a child forgets its grandparents',                     "anc[fslot] <= anc[xth] | me; par[fslot] <= xth;", "anc[fslot] <= me; par[fslot] <= xth;"),
 ('a child forgets its parent',                           "anc[fslot] <= anc[xth] | me; par[fslot] <= xth;", "anc[fslot] <= anc[xth]; par[fslot] <= xth;"),
 ('a child records the wrong parent',                     "anc[fslot] <= anc[xth] | me; par[fslot] <= xth;", "anc[fslot] <= anc[xth] | me; par[fslot] <= fslot;"),
 ('usurp kills its own children too',                     ") & ~me & ~desc", ") & ~me"),
 ('usurp spares the parent',                              "(pdesc | ({{(NT-1){1'b0}}, 1'b1} << par[xth])) & ~me & ~desc", "pdesc & ~me & ~desc"),
 ('usurp keeps the old ancestors',                        "anc[xth] <= anc[par[xth]]; par[xth] <= par[par[xth]];", "par[xth] <= par[par[xth]];"),
 ('usurp keeps the old parent',                           "anc[xth] <= anc[par[xth]]; par[xth] <= par[par[xth]];", "anc[xth] <= anc[par[xth]];"),
 ("usurp leaves the dead parent in its children's lists", "if (desc[i]) anc[i][par[xth]] <= 1'b0;", ";"),
 ('usurp without a parent still acts',                    "wire          has_par = anc[xth][par[xth]];", "wire          has_par = 1'b1;"),
 ('an ended thread stays in its children\'s lists',       "if (ended) for (i = 0; i < NT; i = i + 1) anc[i][xth] <= 1'b0;", ";"),
 ('cut also kills the cutter',                            "~ir[16] ? desc :", "~ir[16] ? (desc | me) :"),
 ('a fork into a full table is not flagged',              "end else ev_spin <= 1'b1;", "end"),
]

def one(i, cases):
    what, old, new = BUGS[i]
    src = open(f'{root}/src/{F}').read()
    if src.count(old) != 1: return i, what, f'SOURCE CHANGED ({src.count(old)} matches)', None
    d = tempfile.mkdtemp()
    try:
        for x in ('src', 'sim', 'tools'):
            shutil.copytree(f'{root}/{x}', f'{d}/{x}', ignore=shutil.ignore_patterns('obj', '__pycache__'))
        open(f'{d}/src/{F}', 'w').write(src.replace(old, new))
        subprocess.run(['sed', '-i', 's/-O3 -CFLAGS -O2/-CFLAGS -O0/', f'{d}/sim/build.sh'])
        r = subprocess.run(['sh', f'{d}/sim/build.sh'], capture_output=True, text=True)
        if r.returncode: return i, what, 'does not build', None
        r = subprocess.run([sys.executable, f'{d}/tools/lockstep.py', str(cases), 'planted'], capture_output=True, text=True)
        m = re.search(r'MISMATCH seed planted/(\d+)', r.stdout)
        if m: return i, what, 'caught', int(m.group(1)) + 1
        return i, what, 'MISSED' if r.returncode == 0 else 'error: ' + (r.stderr.strip().split('\n') or ['?'])[-1][:80], None
    finally:
        shutil.rmtree(d, ignore_errors=True)

if __name__ == '__main__':
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    jobs = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    todo = list(range(len(BUGS)))
    with ThreadPoolExecutor(jobs) as ex: res = list(ex.map(lambda i: one(i, cases), todo))
    real = [r for r in res if 'no effect expected' not in r[1]]
    caught = sum(r[2] == 'caught' for r in real)
    for i, what, how, at in res:
        print(f'{how:8} {"after " + str(at) + " programs" if at else "":22} {what}')
    print(f'{caught} of {len(real)} caught with up to {cases} random programs each')
    sys.exit(caught != len(real))
