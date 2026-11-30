#!/usr/bin/env python3
"""Reject wrong launch numbers, inconsistent raw timing and stale stage identities."""
import argparse
import csv
import io
import re
from pathlib import Path
import runpy
import shutil
import tempfile

HERE=Path(__file__).resolve().parent
V=runpy.run_path(str(HERE/'review-mega-busy-boundary.py'));B=V['B']

def fail(fn):
    try:fn()
    except (ValueError,AssertionError):return
    raise AssertionError('corrupt evidence accepted')

def test(kit,root,other,routed):
    result=V['audit'](kit,root,routed,other);_,fast=B['sources'](kit);case='direct_reads';src=None;sid='-';end=None
    for i in range(3 if routed else 1):
        r,src,beg,end=V['inspect_stage'](other,case,i,src,sid,end);sid=r['checkpoint_sha256']
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);original=src.parent
        for p in original.iterdir():
            if p.suffix in ('.rpt','.tsv'):shutil.copyfile(p,d/p.name)
        fn=lambda:V['timing_scope'](d,fast,beg,end,routed);fn();raw=(d/'paths.tsv').read_bytes();fields=raw.decode().splitlines()[0].split('\t')
        def corrupt(kind):
            tab=list(csv.DictReader(io.StringIO(raw.decode()),delimiter='\t'))
            if kind=='omitted':tab.pop(0)
            elif kind=='wrong_launch':tab[0]['from']=tab[1]['from']
            elif kind=='wrong_delay':next(row for row in tab if row['group']=='feedback')['data_ns']='55.222'
            elif kind=='swap_read':next(row for row in tab if row['group']=='read')['to']='capture_reg[7]/D'
            with (d/'paths.tsv').open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=fields,delimiter='\t');w.writeheader();w.writerows(tab)
            fail(fn);(d/'paths.tsv').write_bytes(raw)
        for kind in ('omitted','wrong_launch','wrong_delay','swap_read'):corrupt(kind)
        p='detail-feedback-all-max.rpt';good=(d/p).read_bytes();(d/p).write_bytes((root/B['STAGES'][i]/'stock'/p).read_bytes());fail(fn);(d/p).write_bytes(good);fn()
        if routed:
            report=d/'detail-fast_worst-all-max.rpt';rawr=report.read_bytes()
            for pattern,repl in [(rb'(net \(fo=\d+, )routed\)',rb'\1estimated)'),(rb'(net \(fo=\d+, unset\)[^\r\n]+?)\bclk(\r?\n)',rb'\1foreign_clk\2')]:
                bad,k=re.subn(pattern,repl,rawr,count=1);assert k==1;report.write_bytes(bad);fail(fn);report.write_bytes(rawr)
            fn()
        fail(lambda: B['checkpoint'](src,1 if i==2 else 2))
    print('REJECTED '+str(8 if routed else 6)+' corruptions; both original cases verified. stage='+result['cases'][case]['metrics']['state'])

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('kit',type=Path);a.add_argument('stock_root',type=Path);a.add_argument('candidate_root',type=Path);a.add_argument('--optimized-only',action='store_true');p=a.parse_args();test(*(v.resolve(strict=True) for v in (p.kit,p.stock_root,p.candidate_root)),not p.optimized_only)
