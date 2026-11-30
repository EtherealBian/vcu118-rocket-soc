#!/usr/bin/env python3
"""Negative controls on the exact timing-candidate tail observer and reference comparators."""
import argparse
import json
from pathlib import Path
import re
import runpy
import shutil
import tempfile

V=runpy.run_path(str(Path(__file__).with_name('test-mega-timing-pair-tail.py')));R,T,F=V['R'],V['T'],V['F'];need=V['need']

def reject(fn,msg):
    try:fn()
    except ValueError as e:need(msg in str(e),'unexpected diagnostic: '+str(e));return
    raise AssertionError('bad evidence accepted')

def test(kit,short,tools,guest,oracle,stock,out):
    ref=V['doc']('perf-strict-target-tail.json');prior=V['doc']('perf-mega175-recovery-tail.json');need(json.loads((out/'result.json').read_bytes())['physical_kit_sha256']==V['doc']('perf-mega175-timing-pair.json')['candidate_sha256'],'wrong completed replay')
    s='performance';oracle_s=T['oracle'](oracle/('oracle-'+s),s);V['short_objects'](kit,kit,short,tools)
    def measured(d):
        row=R['inspect'](d,s,oracle_s,ref['results'][s],stock);need(row==prior['results'][s] and row['candidate_minus_stock_cycles']==[0]*8,'changed reference event or cycle');return row
    baseline=measured(out);need(baseline['user_window_instructions']==2695170,'wrong sample');snap=json.loads((guest/s/'in.json').read_bytes());last=json.loads((guest/s/'out.json').read_bytes());T['check_fences'](snap,last);snap['regs'][25]=4;reject(lambda:T['check_fences'](snap,last),'wrong target-tail guest fence')
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp); paths={k:d/(s+'.'+k) for k in ('pc','uart','events')}
        for n,p in paths.items():shutil.copyfile(out/(s+'.'+n),p)
        need(measured(d)==baseline,'fixture differs before negative checks')
        def rawcheck():
            r=F['read_raw'](d,s);return T['REVIEW']['inspect'](r['events'].decode('ascii'),r['uart'],r['pc'],oracle_s,target_tail=True)
        def rejected():
            try:measured(d)
            except ValueError:return
            raise AssertionError('corrupt actual evidence accepted')
        a=paths['pc'].read_bytes();z=bytearray(a);z[(len(a)//8)*4]^=4;paths['pc'].write_bytes(z);rejected();paths['pc'].write_bytes(a[:-4]);rejected();paths['pc'].write_bytes(a)
        paths['events'].write_bytes((short/(s+'.events')).read_bytes());rejected();paths['events'].write_bytes((out/(s+'.events')).read_bytes());raw=paths['events'].read_text();m=re.search(r'fences=(\d+,)(\d+),',raw);need(m,'missing fences');paths['events'].write_text(raw[:m.start(2)]+str(int(m[2])+1)+raw[m.end(2):]);shift=rawcheck();need(shift['user_window_cycles']==baseline['user_window_cycles'] and shift['by_round_cycles']!=baseline['by_round_cycles'],'not an equal-total cycle control');reject(lambda:measured(d),'changed reference event or cycle');paths['events'].write_text(raw)
        u=paths['uart'].read_bytes();paths['uart'].write_bytes(u[:-1]);rejected();paths['uart'].write_bytes(u);need(measured(d)==baseline,'fixture did not restore')
    print('Rejected four-round target count and observer, truncated and changed retire trace, shifted internal cycle fence with unchanged total, and truncated UART. Originals unchanged.')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ('model_kit','short_run','tools','tail_guest','tail_oracle','stock_tail','candidate_tail'):ap.add_argument(n,type=Path)
    a=ap.parse_args();test(*(p.resolve(strict=True) for p in vars(a).values()))
