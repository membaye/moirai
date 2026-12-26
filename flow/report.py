#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""What a layout run did, read from its LibreLane run directory.

    python3 flow/report.py [runs/wokwi] [--label NAME] [--out DIR] [--brief]

Prints a Markdown summary (area after each stage, hold and repair buffers,
global-routing use per layer, the detailed router's violation count pass by
pass, timing, and a map of where the router is stuck).  It works on a run that
is still going or was stopped, which is when it is needed most.

--out DIR   also copy the run's text files (logs, reports, metrics) there and
            write summary.md / summary.json, to keep as a build artifact
--brief     one line, for a heartbeat while the flow runs

Everything is parsed from logs, so every reader is allowed to find nothing.
"""
import glob, json, os, re, shutil, sys

DIE = (1724.16, 710.64)
MACROS = {'imem': (3.36, 3.78, 420.0, 195.12), 'dmem': (3.36, 340.2, 420.0, 531.54)}
NUM = r'(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)'


def steps(run):
    """[(number, name, path)] in flow order."""
    out = []
    for d in glob.glob(os.path.join(run, '*')):
        m = re.match(r'(\d+)-(.+)', os.path.basename(d))
        if m and os.path.isdir(d): out.append((int(m.group(1)), m.group(2), d))
    return sorted(out)


def text(path, cap=40 << 20):
    try:
        with open(path, errors='replace') as f: return f.read(cap)
    except OSError:
        return ''


def step_log(d):
    return '\n'.join(text(p) for p in sorted(glob.glob(os.path.join(d, '*.log'))))


def last(pat, s, cast=float, flags=re.M):
    m = re.findall(pat, s, flags)
    if not m: return None
    v = m[-1]
    try: return cast(v) if not isinstance(v, tuple) else tuple(cast(x) for x in v)
    except (TypeError, ValueError): return None


def cell_report(s):
    """The last 'Cell type report' table in a log: {kind: (count, area)}."""
    i = s.rfind('Cell type report')
    if i < 0: return None
    rows = {}
    for line in s[i:].split('\n')[1:40]:
        m = re.match(r'\s*([A-Za-z][A-Za-z \-/]*?)\s+(\d+)\s+' + NUM + r'\s*$', line)
        if m: rows[m.group(1).strip()] = (int(m.group(2)), float(m.group(3)))
        elif rows: break
    return rows or None


def grt_table(s):
    """Final congestion report: {layer: (resource, demand, pct, maxh, maxv, total)} and raw capacities."""
    i = s.rfind('Final congestion report')
    if i < 0: return None, {}
    rows = {}
    for line in s[i:].split('\n')[1:30]:
        m = re.match(r'\s*(\w*Metal\d|Total)\s+(\d+)\s+(\d+)\s+' + NUM + r'%\s+(\d+)\s*/\s*(\d+)\s*/\s*(\d+)', line)
        if m: rows[m.group(1)] = (int(m.group(2)), int(m.group(3)), float(m.group(4)),
                                  int(m.group(5)), int(m.group(6)), int(m.group(7)))
    raw = {m.group(1): int(m.group(2)) for m in
           re.finditer(r'^\s*(\w*Metal\d)\s+(?:Horizontal|Vertical)\s+(\d+)\s+\d+\s+' + NUM + '%', s, re.M)}
    return rows or None, raw


def final_rows(s):
    """Last rows of the repair_timing tables: ((wns, tns, endpoints) for setup, wns for hold)."""
    lines = s.split('\n'); setup = hold = None
    for i, line in enumerate(lines):
        if not re.match(r'\s*final\s*\|', line): continue
        row = line + (lines[i + 1] if i + 1 < len(lines) and lines[i + 1].lstrip().startswith('|') else '')
        f = [x.strip() for x in row.split('|')]
        try:
            if len(f) >= 10: setup = (float(f[7]), float(f[8]), int(f[9]))
            elif len(f) >= 7: hold = float(f[5])
        except ValueError:
            pass
    return setup, hold


def drc_files(d):
    """The router's violation reports, oldest first (by the pass number in the name when there is one)."""
    out = []
    for p in glob.glob(os.path.join(d, '**', '*'), recursive=True):
        if os.path.isfile(p) and 'violation type' in text(p, 4096):
            nums = re.findall(r'(\d+)', os.path.basename(p))
            out.append((int(nums[-1]) if nums else 10 ** 9, os.path.getmtime(p), p))
    return [p for _, _, p in sorted(out)]


def drc_parse(path):
    """TritonRoute report -> [(type, layer, x, y, nets)]."""
    v, kind, src = [], '?', ''
    for line in text(path).split('\n'):
        m = re.match(r'\s*violation type:\s*(.+)', line)
        if m: kind = m.group(1).strip(); src = ''; continue
        m = re.match(r'\s*srcs:\s*(.+)', line)
        if m: src = m.group(1).strip(); continue
        m = re.search(r'bbox\s*=\s*\(\s*' + NUM + r'\s*,\s*' + NUM + r'\s*\)\s*-\s*\(\s*' + NUM + r'\s*,\s*' + NUM +
                      r'\s*\)\s*on Layer\s*(\S+)', line)
        if m:
            x0, y0, x1, y1 = (float(m.group(i)) for i in range(1, 5))
            v.append((kind, m.group(5), (x0 + x1) / 2, (y0 + y1) / 2, src))
    return v


def where(x, y):
    """Plain words for a spot on the die."""
    for name, (x0, y0, x1, y1) in MACROS.items():
        face = y1 if name == 'imem' else y0          # the side the signal pins are on
        if x0 - 1 <= x <= x1 + 1:
            if abs(y - face) <= 3: return f"at {name}'s pin row (x {x - x0:.1f} along it)"
            if y0 <= y <= y1: return f'over {name}, {abs(y - face):.0f} um from its pins'
            if abs(y - face) <= 30 and (y > y1 or y < y0): return f"{abs(y - face):.0f} um in front of {name}'s pins"
    if x <= 421: return 'in the pocket above dmem, under the pins' if y > 531 else 'between the memories' if 195 < y < 340 else 'left column'
    if y > DIE[1] - 12 and x < 200: return 'at the top-edge pins'
    return 'in the logic'


def heat(points, cols=64, rows=20):
    """Text map of the die, north up.  Digits and letters grow with the count; m marks the two memories."""
    if not points: return ''
    g = [[0] * cols for _ in range(rows)]
    for x, y in points:
        c = min(cols - 1, max(0, int(x / DIE[0] * cols))); r = min(rows - 1, max(0, int(y / DIE[1] * rows)))
        g[r][c] += 1
    top = max(max(r) for r in g)
    shade = ' .:-=+*#%@'
    out = []
    for r in range(rows - 1, -1, -1):
        line = ''
        for c in range(cols):
            x = (c + .5) / cols * DIE[0]; y = (r + .5) / rows * DIE[1]
            inm = any(a <= x <= b2 and b <= y <= d for a, b, b2, d in MACROS.values())
            n = g[r][c]
            line += shade[min(9, 1 + int(8.999 * n / top))] if n else ('m' if inm else ' ')
        out.append('|' + line + '|')
    return '\n'.join(['+' + '-' * cols + '+'] + out + ['+' + '-' * cols + '+',
                     f'darkest cell: {top} markers; m = memory macro; the pins are along the top edge at the left'])


def sta_paths(d, n=8):
    """Worst paths of the newest STA step: [(slack, corner, start, end)]."""
    out = []
    for p in glob.glob(os.path.join(d, '**', 'max*.rpt'), recursive=True) + glob.glob(os.path.join(d, '**', 'sta.log'), recursive=True):
        corner = os.path.basename(os.path.dirname(p)); s = text(p, 8 << 20)
        for m in re.finditer(r'Startpoint:\s*(\S+).*?Endpoint:\s*(\S+).*?' + NUM + r'\s+slack \((?:VIOLATED|MET)\)', s, re.S):
            out.append((float(m.group(3)), corner, m.group(1), m.group(2)))
    seen, uniq = set(), []
    for x in sorted(out):
        if (x[1], x[3]) not in seen: seen.add((x[1], x[3])); uniq.append(x)
    return uniq[:n]


def metrics(run, st):
    """The newest metrics, and for each the step that last changed it.  The mid-flow timing steps look at
    one corner only, so the other corners' numbers can be much older than they seem."""
    cur, since, src = {}, {}, None
    for n, name, d in st:
        try:
            j = json.load(open(os.path.join(d, 'state_out.json')))
        except (OSError, ValueError):
            continue
        j = j.get('metrics', j) if isinstance(j, dict) else None
        if not isinstance(j, dict) or not j: continue
        for key, v in j.items():
            if cur.get(key, None) != v: since[key] = f'{n}-{name}'
        cur, src = j, os.path.relpath(os.path.join(d, 'state_out.json'), run)
    try:
        j = json.load(open(os.path.join(run, 'final', 'metrics.json')))
        if isinstance(j, dict) and j:
            for key, v in j.items():
                if cur.get(key, None) != v: since[key] = 'final'
            cur, src = j, 'final/metrics.json'
    except (OSError, ValueError):
        pass
    return cur, src, since


def collect(run):
    st = steps(run)
    r = dict(run=run, steps=[f'{n}-{name}' for n, name, _ in st], stages=[], repairs=[], grt=[], drt=None)
    if not st: return r
    for n, name, d in st:
        s = step_log(d)
        if 'detailedrouting' in name:
            # OpenROAD's own log is written in blocks and can be empty for hours; the flow's console log is not
            if 'Number of violations' not in s:
                f = text(os.path.join(run, 'flow.log'))
                i = f.rfind("OpenROAD.DetailedRouting'")
                if i >= 0: s = s + '\n' + f[i:]
            fs = drc_files(d)
            if fs:
                r['drc_file'] = os.path.relpath(fs[-1], run); r['drc'] = drc_parse(fs[-1])
                r['drc_counts'] = [(os.path.basename(p), len(drc_parse(p))) for p in fs[-12:]]
                r['passes'] = []                       # [(pass number, markers)], oldest first
                for p in fs:
                    nums = re.findall(r'(\d+)', os.path.basename(p))
                    if nums: r['passes'].append((int(nums[-1]), text(p).count('violation type:')))
            if not s: r['drt'] = dict(step=f'{n}-{name}', violations=[], started=0, progress=None, done=False, nets=None)
        if not s: continue
        if 'yosys-synthesis' in name:
            r['synth_area'] = last(r"Chip area for (?:top )?module '[^']*':\s*" + NUM, s)
            r['flops'] = last(r'"sg13cmos5l_dfrbpq_1":\s*(\d+)', s, int)
            r['abc'] = last(r'Gates\s*=\s*(\d+).*?Area\s*=\s*' + NUM + r'.*?Delay\s*=\s*' + NUM + ' ps', s, float, re.S)
        if 'floorplan' in name:
            r['core_area'] = last(r'IFP-0102\] Core area:\s*' + NUM, s) or r.get('core_area')
            m = re.search(r'Die BBox:\s*\(\s*' + NUM + r'\s+' + NUM + r'\s*\)\s*\(\s*' + NUM + r'\s+' + NUM, s)
            if m: r['die'] = (float(m.group(3)), float(m.group(4)))
        if 'globalplacement' in name and 'skipio' not in name:
            r['gpl_util'] = last(r'GPL-0019\] Utilization:\s*' + NUM, s)
            r['gpl_density'] = last(r'GPL-0023\] Placement target density:\s*' + NUM, s)
            r['gpl_overflow_tiles'] = last(r'GPL-0042\] Number of overflowed tiles:\s*(\d+)', s, int)
            r['hpwl'] = last(r'GPL-1018\] Final HPWL \(um\):\s*' + NUM, s)
        c = cell_report(s)
        if c: r['stages'].append((f'{n}-{name}', c))
        rep = {}
        v = last(r'RSZ-0038\] Inserted (\d+) buffers in (\d+) nets', s, int)
        if v: rep['buffers'] = v
        v = last(r'RSZ-0094\] Found (\d+) endpoints with setup violations', s, int)
        if v is not None: rep['setup_endpoints'] = v
        v, h = final_rows(s)
        if v: rep['setup_final'] = v
        if h is not None: rep['hold_final'] = h
        v = last(r'RSZ-0046\] Found (\d+) endpoints with hold violations', s, int)
        if v is not None: rep['hold_endpoints'] = v
        v = last(r'RSZ-0032\] Inserted (\d+) hold buffers', s, int)
        if v is not None: rep['hold_buffers'] = v
        if rep: r['repairs'].append((f'{n}-{name}', rep))
        t, raw = grt_table(s)
        if t: r['grt'].append((f'{n}-{name}', t, raw, last(r'GRT-0018\] Total wirelength:\s*(\d+)', s, int)))
        if 'detailedrouting' in name:
            viol = [int(x) for x in re.findall(r'Number of violations = (\d+)', s)]
            r['drt'] = dict(step=f'{n}-{name}', violations=viol,
                            started=len(re.findall(r'Start \d+\w* [a-z ]*iteration', s)),
                            progress=last(r'Completing (\d+)% with (\d+) violations', s, int),
                            done=bool(re.search(r'DRT-0198|Complete detail routing', s)),
                            nets=last(r'Number of nets:\s*(\d+)', s, int))
        if re.search(r'sta(pre|mid|post)pnr', name):
            p = sta_paths(d)
            if p: r['paths'] = (f'{n}-{name}', p)
    r['metrics'], r['metrics_from'], r['metrics_since'] = metrics(run, st)
    r['gds'] = bool(glob.glob(os.path.join(run, 'final', 'gds', '*.gds')))
    err = text(os.path.join(run, 'error.log'))
    r['errors'] = [l for l in err.split('\n') if l.strip()][-12:]
    fl = text(os.path.join(run, 'flow.log'))
    r['flow_tail'] = [l.rstrip() for l in fl.split('\n') if l.strip()][-14:] if r['gds'] or (r['drt'] and r['drt']['done']) else []
    return r


CAP = 20000          # the router's report files stop near this many markers


def hopeless(r):
    """A reason to stop the run now, or None.  Thresholds are several times above the one run that converged
    (4,872 markers after pass 3, 621 after pass 5, 90 after pass 10), so a run that is merely slow survives."""
    d = r.get('drt')
    seq = [(i, v) for i, v in enumerate(d['violations'])] if d and d['violations'] else r.get('passes') or []
    if not seq: return None
    n, v = seq[-1]
    for at, limit in ((10, 1000), (5, 5000), (3, 12000)):
        if n >= at and v > limit:
            return f'detailed routing has {v:,}{"+" if v >= CAP else ""} violations after pass {n}; a run that finishes is under {limit:,} by then'
    return None


def named(v, n=10):
    """Which signals the violations sit on: design names with their indices dropped, most frequent first."""
    c = {}; made = logic = 0
    for _, _, _, _, src in v:
        for net in re.findall(r'net:(\S+)', src):
            if re.match(r'net\d+$', net): made += 1
            elif re.match(r'_\d+_$', net): logic += 1
            else:
                key = re.sub(r'\\?\[\d+\\?\]', '[]', net); c[key] = c.get(key, 0) + 1
    return sorted(c.items(), key=lambda z: -z[1])[:n], made, logic


def brief(r):
    if not r['steps']: return 'no steps yet'
    out = [f"at {r['steps'][-1]}"]
    if r['grt']:
        t = r['grt'][0][1]
        if 'Total' in t: out.append(f"global routing {t['Total'][2]:.1f}% used, overflow {t['Total'][5]}")
    d = r['drt']
    if d and not d['violations'] and r.get('passes'):
        out.append('detailed routing, violations by pass ' + ' '.join(f'{v}{"+" if v >= CAP else ""}' for _, v in r['passes'][-8:]))
    elif d:
        out.append(f"detailed routing pass {max(len(d['violations']), d['started'] - 1, 0)}" +
                   (f", violations by pass {'..' if len(d['violations']) > 8 else ''}{d['violations'][-8:]}" if d['violations'] else ', first pass still running') +
                   (f", now {d['progress'][0]}% with {d['progress'][1]}" if d['progress'] else ''))
    if r.get('drc') and len(r['drc']) <= 12:
        out.append('left: ' + ', '.join(f'{kind} {lay} ({x:.1f}, {y:.1f}) {where(x, y)}' for kind, lay, x, y, _ in r['drc']))
    if r['gds']: out.append('GDS written')
    return '; '.join(out)


def k(x): return '-' if x is None else f'{x / 1000:,.1f}k'


def markdown(r, label):
    o = [f'## Layout run{": " + label if label else ""}', '']
    if not r['steps']:
        return '\n'.join(o + ['No LibreLane step directories found: the flow did not start.'])
    d = r['drt']
    if r['gds']: head = 'Finished: a GDS was written.'
    elif d and d['done']: head = f"Detailed routing finished; the flow stopped later, in `{r['steps'][-1]}`."
    else: head = f"Stopped in `{r['steps'][-1]}`."
    o += [f'**{head}**', '']
    core = r.get('core_area')
    # ---- area by stage
    if r['stages']:
        o += ['### Cells', '', '| after step | std cells | area um2 | of which repair buffers | clock buffers |',
              '|---|---|---|---|---|']
        for name, c in r['stages']:
            if not any(x in name for x in ('floorplan', 'repairdesignpostgpl', 'cts', 'resizertimingpostcts', 'globalrouting',
                                           'resizertimingpostgrt', 'repairdesignpostgrt', 'detailedrouting')) or 'sta' in name: continue
            mac = c.get('Macro', (0, 0))
            junk = sum(c.get(x, (0, 0))[1] for x in ('Fill cell', 'Tap cell', 'Antenna cell'))
            junkn = sum(c.get(x, (0, 0))[0] for x in ('Fill cell', 'Tap cell', 'Antenna cell'))
            tot = c.get('Total', (0, 0))
            o.append(f"| {name} | {tot[0] - mac[0] - junkn:,} | {tot[1] - mac[1] - junk:,.0f} | "
                     f"{c.get('Timing Repair Buffer', (0, 0))[0]:,} ({c.get('Timing Repair Buffer', (0, 0))[1]:,.0f} um2) | "
                     f"{c.get('Clock buffer', (0, 0))[0]:,} |")
        name, c = r['stages'][-1]
        if core and 'Total' in c and 'Macro' in c:
            std = c['Total'][1] - c['Macro'][1] - sum(c.get(x, (0, 0))[1] for x in ('Fill cell', 'Tap cell', 'Antenna cell'))
            free = core - 179244.6     # two memories and their halo, as the placer counts them
            o += ['', f"Synthesis gave {k(r.get('synth_area'))} um2 with {r.get('flops') or '?'} flops. "
                      f"Last count ({name}): **{std:,.0f} um2 of cells, {100 * std / free:.1f}% of the area outside the memories**."]
        o.append('')
    if r['repairs']:
        o += ['### Buffers and timing repair', '']
        for name, rep in r['repairs']:
            bits = []
            if 'buffers' in rep: bits.append(f"{rep['buffers'][0]:,} buffers on {rep['buffers'][1]:,} nets for slew, load and fanout")
            if 'setup_endpoints' in rep: bits.append(f"{rep['setup_endpoints']} endpoints failed setup before repair")
            if 'setup_final' in rep:
                w, t, n = rep['setup_final']; bits.append(f"after repair the worst is {w:+.3f} ns ({n} endpoints short)")
            if 'hold_endpoints' in rep: bits.append(f"{rep['hold_endpoints']:,} endpoints needed hold repair")
            if 'hold_buffers' in rep: bits.append(f"**{rep['hold_buffers']:,} hold buffers**")
            if 'hold_final' in rep: bits.append(f"worst hold slack then {rep['hold_final']:+.3f} ns")
            o.append(f"- `{name}`: " + '; '.join(bits))
        o.append('')
    # ---- global routing
    for name, t, raw, wl in r['grt'][:1] + r['grt'][-1:] if len(r['grt']) > 1 else r['grt']:
        o += [f'### Global routing (`{name}`)', '', '| layer | tracks offered | used | % of offered | % of all tracks | overflow |', '|---|---|---|---|---|---|']
        for lay, (res, dem, pct, mh, mv, tot) in t.items():
            if res == 0 and dem == 0: continue
            rw = sum(raw.values()) if lay == 'Total' else raw.get(lay)
            o.append(f"| {lay} | {res:,} | {dem:,} | {pct:.1f} | {100 * dem / rw:.1f} | {tot:,} |" if rw else
                     f"| {lay} | {res:,} | {dem:,} | {pct:.1f} | | {tot:,} |")
        if wl: o += ['', f'{wl / 1e6:.2f} m of wire.' + ('' if t.get('Total', (0,) * 6)[5] else ' **No overflow: every net has a legal guide.**')]
        o.append('')
    # ---- detailed routing
    if d:
        o += ['### Detailed routing', '']
        if d['violations']:
            o.append('Violations after each pass: **' + ' -> '.join(f'{v:,}' for v in d['violations']) + '**')
        else:
            if r.get('passes'):
                o.append("Violations after each pass, from the router's report files (they stop at 20,000): **" +
                         ' -> '.join(f'{v:,}{"+" if v >= CAP else ""}' for _, v in r['passes']) + '**')
            else:
                o.append('The first pass had not finished. (It prints nothing until it does; on this design that can take over half an hour.)')
        if d['progress'] and not d['done']: o.append(f"\nLast progress line: {d['progress'][0]}% of a pass, {d['progress'][1]:,} violations.")
        if d['done']: o.append('\nRouting completed.')
        o.append('')
    why = hopeless(r)
    if why: o += [f'**Not converging:** {why}.', '']
    if r.get('drc') is not None:
        v = r['drc']; by = {}
        for kind, lay, x, y, src in v: by[(kind, lay)] = by.get((kind, lay), 0) + 1
        o += [f"### Where the router is stuck (`{r['drc_file']}`, {len(v):,} markers)", '',
              ', '.join(f'{kind} on {lay}: {n:,}' for (kind, lay), n in sorted(by.items(), key=lambda z: -z[1])[:10]), '']
        top, made, logic = named(v)
        if top:
            o += ['On which signals (indices dropped): ' + ', '.join(f'`{k}` {n:,}' for k, n in top) +
                  f'; {made:,} on nets the flow made (buffers), {logic:,} on unnamed logic.', '']
        if 0 < len(v) <= 60:
            o += ['| # | kind | layer | x um | y um | where | between |', '|---|---|---|---|---|---|---|']
            o += [f'| {i + 1} | {kind} | {lay} | {x:.2f} | {y:.2f} | {where(x, y)} | `{src[:110]}` |'
                  for i, (kind, lay, x, y, src) in enumerate(sorted(v, key=lambda z: (z[2], z[3])))]
            o.append('')
        if v: o += ['```', heat([(x, y) for _, _, x, y, _ in v]), '```', '']
    # ---- timing
    m = r['metrics']
    if m:
        since = r.get('metrics_since', {})
        corners = sorted({key.split('corner:')[1] for key in m if 'corner:' in key and '__' not in key.split('corner:')[1]})
        if corners:
            o += ['### Timing by corner', '', '| corner | setup slack ns | setup failures | hold slack ns | hold failures | as of step |', '|---|---|---|---|---|---|']
            for c in corners:
                g = lambda key: m.get(f'{key}__corner:{c}')
                f = lambda v, sign=False: '-' if v is None else (f'{v:+.3f}' if sign else f'{v}')
                o.append(f"| {c} | {f(g('timing__setup__ws'), True)} | {f(g('timing__setup_vio__count'))} | {f(g('timing__hold__ws'), True)} | "
                         f"{f(g('timing__hold_vio__count'))} | {since.get(f'timing__setup__ws__corner:{c}', '?')} |")
            o += ['', 'A corner whose numbers date from `staprepnr` was last timed on the unbuffered netlist, before placement: ignore it.', '']
        o += [f"### Metrics (`{r['metrics_from']}`)", '']
        want = ('route__drc_errors', 'route__wirelength', 'antenna__violating', 'design__instance__utilization', 'design__instance__area__stdcell',
                'drc_error', 'lvs', 'xor_difference', 'design__violations', 'clock__skew__worst_setup', 'timing__setup__ws', 'timing__hold__ws',
                'design__max_slew_violation__count', 'design__max_cap_violation__count', 'route__antenna')
        rows = sorted((key, v) for key, v in m.items() if any(w in key for w in want) and 'corner:' not in key and not isinstance(v, (dict, list)))
        o += ['| metric | value | as of step |', '|---|---|---|'] + \
             [f"| {key} | {v:.4g} | {since.get(key, '')} |" if isinstance(v, float) else f"| {key} | {v} | {since.get(key, '')} |" for key, v in rows[:60]]
        o.append('')
    if r.get('paths'):
        name, p = r['paths']
        o += [f'### Worst timing paths (`{name}`)', '', '| slack ns | corner | from | to |', '|---|---|---|---|'] + \
             [f'| {s:+.2f} | {c} | `{a}` | `{b}` |' for s, c, a, b in p] + ['']
    if r['errors']:
        o += ['### error.log (tail)', '', '```'] + [e[:300] for e in r['errors']] + ['```', '']
    if r.get('flow_tail'):
        o += ['### How the flow ended (flow.log, last lines)', '', '```'] + [e[:300] for e in r['flow_tail']] + ['```', '']
    return '\n'.join(o)


def keep(run, out):
    """Copy the run's text files, smallest first, within a budget."""
    files = []
    for p in glob.glob(os.path.join(run, '**', '*'), recursive=True):
        if os.path.isfile(p) and re.search(r'\.(log|rpt|json|drc|txt|sdc|tcl|abc)$', p) and not os.path.islink(p):
            n = os.path.getsize(p)
            if n <= (12 << 20): files.append((n, p))
    budget = 200 << 20
    for n, p in sorted(files):
        if n > budget: break
        budget -= n
        q = os.path.join(out, 'run', os.path.relpath(p, run)); os.makedirs(os.path.dirname(q), exist_ok=True)
        try: shutil.copyfile(p, q)
        except OSError: pass


def main(a):
    run = next((x for x in a if not x.startswith('--') and os.path.isdir(x)), 'runs/wokwi')
    opt = lambda n: a[a.index(n) + 1] if n in a and a.index(n) + 1 < len(a) else None
    r = collect(run)
    global DIE
    if r.get('die'): DIE = r['die']
    if '--hopeless' in a:                 # exit 3 with the reason when the run is not worth more hours
        why = hopeless(r)
        if why: print(why); sys.exit(3)
        return
    if '--brief' in a:
        print(brief(r)); return
    md = markdown(r, opt('--label'))
    print(md)
    out = opt('--out')
    if out:
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, 'summary.md'), 'w').write(md + '\n')
        slim = dict(r)
        json.dump(slim, open(os.path.join(out, 'summary.json'), 'w'), indent=1, default=str)
        keep(run, out)


if __name__ == '__main__':
    main(sys.argv[1:])
