#!/usr/bin/env python3
"""Real-log rejection controls for comparing the paired placements, without opening Vivado."""
import argparse
from pathlib import Path
import re
import runpy
V=runpy.run_path(str(Path(__file__).with_name('review-mega-pair-placement.py')))

def reject(f):
    try:f()
    except ValueError:return
    raise AssertionError('foreign or malformed evidence accepted')

def test(r,rl,c,cl,k):
    result=V['compare'](r,rl,c,cl,k); raw=cl.read_text(errors='replace').split('\nVCU118_STAGE=place\n')[1].split('\nPAIR_SAVED=placed_before_physopt.dcp\n')[0];actions=V['physical_actions'];dims=V['region_sizes'];levels=result['candidate']['embedded_congestion_N_E_S_W'];assert actions(raw,False)==result['candidate']['global_placement_physical_actions'];assert dims(raw,levels)==result['candidate']['estimated_congestion_regions']
    reject(lambda:V['placement'](r,rl,False));reject(lambda:V['placement'](c,rl,True));reject(lambda:V['placement'](c.parent/'post_opt.dcp',cl,False))
    m=re.search(r'(?m)^INFO: \[Physopt 32-665\] Processed cell [^\n]*/dcache/data/array_[0-7]_1/[^\n]+registers were pushed out\.$',raw);assert m
    reject(lambda:actions(raw[:m.start()]+raw[m.end():],False));swapped=re.sub(r'(array_[0-7])_1/',r'\1_0/',m[0],count=1);assert swapped!=m[0];reject(lambda:actions(raw[:m.start()]+swapped+raw[m.end():],False));reject(lambda:actions(raw.replace(m[0],m[0].replace('64 registers','32 registers'),1),False))
    reject(lambda:dims(raw.replace('SLR2:\n','SLR0:\n'),levels));wrong={n:list(v) for n,v in levels.items()};wrong['Global'][0]=(wrong['Global'][0]+1)%8;reject(lambda:dims(raw,wrong))
    print('Rejected eight mixed stage, swapped SLR/port, missing-cell or changed-count controls')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('reference_dcp','reference_log','candidate_dcp','candidate_log','kit'):p.add_argument(n,type=Path)
    a=p.parse_args();test(*(v.resolve(strict=True) for v in vars(a).values()))
