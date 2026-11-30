#!/usr/bin/env python3
"""Reconcile retired-width histograms separately from the exact four/eight round fences."""
import argparse
import json
from pathlib import Path
import runpy
from decimal import Decimal

HERE=Path(__file__).resolve().parent;W=runpy.run_path(str(HERE/'test-mega-confirmed-int-tail.py'));F,T,doc,h,need=W['F'],W['T'],W['doc'],W['h'],W['need']

def analyze(short_ref,short_alt,tail_ref,tail_alt,oracle):
    policy=doc('perf-mega175-confirmed-int.json');result={};early=doc('perf-strict-user-window.json');ratio=[]
    for label,tail,base,cand,p0,p1 in [('first_four',False,short_ref,short_alt,'perf-mega175-timing-replay.json','perf-mega175-confirmed-int-replay.json'),('final_eight',True,tail_ref,tail_alt,'perf-mega175-timing-tail.json','perf-mega175-confirmed-int-tail.json')]:
        r0,r1=doc(p0),doc(p1);need(json.loads((base/'result.json').read_bytes())==r0 and json.loads((cand/'result.json').read_bytes())==r1,'wrong capture pair');need((r0['physical_kit_sha256'] if tail else r0['candidate_sha256'])==policy['base_sha256'] and (r1['physical_candidate_sha256'] if tail else r1['candidate_sha256'])==policy['candidate_sha256'],'wrong tested designs');table={}
        for seed in ('performance','validation'):
            tag=T['oracle'](oracle/('oracle-'+seed),seed) if tail else early['results'][seed]; measured=[]
            for folder,record in [(base,r0),(cand,r1)]:
                raw=F['read_raw'](folder,seed);need(F['hashes']({k:folder/(seed+'.'+k) for k in raw})==record['results'][seed]['evidence_sha256'],'changed raw capture');measured.append(T['REVIEW']['inspect'](raw['events'].decode('ascii'),raw['uart'],raw['pc'],tag,include_widths=True,target_tail=tail))
            a,b=measured;need(a['ordered_pc_sha256']==b['ordered_pc_sha256'] and a['by_round_instructions']==b['by_round_instructions'],'different retired work');key='privilege_interval_cycles_by_retired_width_0_to_4';wa,wb=a[key],b[key];dw=[y-x for x,y in zip(wa,wb)]; hot=b['user_window_cycles']-a['user_window_cycles']; delta=b['privilege_interval_cycles']-a['privilege_interval_cycles'];need(len(dw)==5 and sum(dw)==delta and sum(i*x for i,x in enumerate(dw))==0,'inconsistent envelope accounting');q=r1['results'][seed];need(q['delta_cycles']==hot and q['by_round_reference']==a['by_round_cycles'] and q['by_round_candidate']==b['by_round_cycles'],'different window fence comparison');percent=100*Decimal(hot)/Decimal(a['user_window_cycles']);ratio.append(percent);table[seed]=dict(reference_window_cycles=a['user_window_cycles'],candidate_window_cycles=b['user_window_cycles'],window_cycle_pct=format(percent,'.3f'),enclosing_interval_delta_cycles=delta,window_delta_cycles=hot,outside_window_delta_cycles=delta-hot,reference_widths_0_to_4=wa,candidate_widths_0_to_4=wb,delta_widths_0_to_4=dw,ordered_pc_sha256=a['ordered_pc_sha256'])
        result[label]=table
    return dict(scope='One initial four-round and one final eight-round snapshot per seed. Width histograms cover the enclosing privilege interval (including stub), not cache misses or FPGA timings. No board throughput.',confirmed_kit_sha256=policy['candidate_sha256'],reference_kit_sha256=policy['base_sha256'],largest_window_cycle_cost_pct=format(max(ratio),'.3f'),windows=result)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ('short_ref','short_candidate','tail_ref','tail_candidate','tail_oracle'):ap.add_argument(n,type=Path)
    a=ap.parse_args();print(json.dumps(analyze(*(v.resolve(strict=True) for v in vars(a).values())),indent=2))
