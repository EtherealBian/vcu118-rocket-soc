#!/usr/bin/env python3
"""Build/check the 175 MHz full-system candidate from two separately qualified same-cycle transforms."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil

HERE = Path(__file__).resolve().parent
F = runpy.run_path(str(HERE/'test-mega-fetch-row-select.py'))
need, seals = F['need'], F['seals']
LOCK = 'CANDIDATE.sha256'


def h(data): return sha256(data).hexdigest()


def record(n): return json.loads((HERE.parent/'docs'/('perf-mega175-'+n+'.json')).read_bytes())


def assemble(base, backend, out, check_only):
    base, backend = base.resolve(strict=True), backend.resolve(strict=True)
    need(not out.is_symlink(), 'symlink output'); out=out.resolve()
    need(all(a!=b and a not in b.parents and b not in a.parents for a,b in [(base,backend),(base,out),(backend,out)]), 'overlapping kits')
    r,c=record('fetch-row-select'),record('mshr-candidate'); orig, bc=seals(base),seals(backend)
    need(h((base/LOCK).read_bytes())==r['kit_sha256']==c['base_sha256'] and h((backend/LOCK).read_bytes())==c['candidate_sha256'], 'incorrect input kit')
    need(set(orig)==set(bc) and {n:s for n,s in bc.items() if s!=orig[n]}==c['changed'], 'unexpected backend changes')
    leaves = {k:(backend/k).read_bytes() for k in c['changed']}
    p,i = [(base/'rtl'/(n+'.sv')).read_bytes().decode() for n in ('BoomFrontend','ICache')]
    src=F['F']; pp,ii=F['alter'](src['derive'](src['prefix'](p)),i)
    front={n:h(v.encode()) for n,v in [('BoomFrontend',pp),('ICache',ii)]}
    need(front==r['source_sha256']['prefix_rows'], 'not the qualified production text')
    addr=F['consumer'](pp,ii,True); hist=record('f3-history')['cut_sha256']['prefix_and_compare']
    need(h(addr.encode())==r['cut_sha256']['addr_prefix_rows'] and h(F['combined'](pp,addr,hist).encode())==r['cut_sha256']['joined_prefix_rows'] and r['proofs']['joined_prefix_rows']=='equivalent','incorrect frontend cut')
    leaves.update({'rtl/BoomFrontend.sv':pp.encode(),'rtl/ICache.sv':ii.encode()})
    order=(base/'sources.f').read_text().splitlines()
    need(len(set(order))==len(order)==549 and set(order)=={k for k in orig if k.startswith('rtl/')} and set(leaves)<=set(order) and len(leaves)==4,'incorrect integration scope')
    expected=dict(orig); expected.update({n:h(v) for n,v in leaves.items()})
    lock=''.join(f'{s}  {n}\n' for n,s in sorted(expected.items())).encode('ascii')
    if not check_only:
        need(not out.exists(),'destination must be fresh'); shutil.copytree(base,out)
        for k,v in leaves.items(): (out/k).write_bytes(v)
        (out/LOCK).write_bytes(lock)
    need((out/LOCK).read_bytes()==lock and seals(out)==expected, 'final full-system inputs do not match the qualification')
    return dict(scope='Complete candidate physical inputs only. Not synthesis, routed signoff or hardware.',base_sha256=r['kit_sha256'],backend_kit_sha256=c['candidate_sha256'],candidate_sha256=h(lock),sealed_members=len(expected),ordered_hdl=len(order),sources_f_sha256=expected['sources.f'],changed={k:expected[k] for k in sorted(leaves)},frontend_joined_cut_sha256=r['cut_sha256']['joined_prefix_rows'],backend_connected_cut_sha256=c['connected_cut_sha256'])


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ('base','backend','candidate'):ap.add_argument(n,type=Path)
    ap.add_argument('--check-only',action='store_true'); a=ap.parse_args();print(json.dumps(assemble(a.base,a.backend,a.candidate,a.check_only),indent=2))
