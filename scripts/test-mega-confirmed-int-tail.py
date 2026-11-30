#!/usr/bin/env python3
"""Measure only the final eight snapshot rounds for the selective-load-wakeup experiment."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;C=runpy.run_path(str(HERE/'prepare-mega-confirmed-int.py'));V=runpy.run_path(str(HERE/'test-mega-timing-pair-tail.py'));R,F,T,need,h,doc=(V[k] for k in ('R','F','T','need','h','doc'));SEEDS=V['SEEDS']

def bind(base,kit,short,tools,elf,guest,oracle,stock,control):
    rec=doc('perf-mega175-confirmed-int.json');sr=doc('perf-mega175-confirmed-int-replay.json');ct=doc('perf-mega175-timing-tail.json');gold=doc('perf-strict-target-tail.json');need(C['assemble'](base,kit,True)==rec and sr['candidate_sha256']==rec['candidate_sha256'] and sr['control_sha256']==ct['physical_kit_sha256']==rec['base_sha256'],'different four-file / confirmed-only pair')
    need(json.loads((short/'result.json').read_bytes())==sr and h(short/'model')==sr['model_sha256'] and h(short/'inputs.json')==sr['candidate_inputs_sha256'],'unqualified short candidate');pins=json.loads((short/'inputs.json').read_bytes());obj=short/'obj';F['check_translation'](kit,obj);objects=F['hashes']({k:obj/k for k in (*F['DESIGN'][1:],*F['RUNTIME'])});need(objects=={k:pins[k] for k in objects} and pins['CANDIDATE.sha256']==rec['candidate_sha256'] and h(tools/'bin/verilator_bin')==F['VERILATOR'] and json.loads((short/'build.json').read_bytes())==dict(translator_sha256=F['VERILATOR'],kit_sha256=rec['candidate_sha256'],objects=objects,build_log_sha256=h(short/'build.log')),'stale candidate translation or runtime')
    need(json.loads((control/'result.json').read_bytes())==ct and h(control/'model')==ct['tail_model_sha256'] and h(elf)==ct['elf_sha256']==sr['elf_sha256']==gold['elf_sha256'] and h(stock/'inputs.json')==R['STOCK_PINS']==ct['stock_tail_inputs_sha256'],'wrong tail comparison control')
    sp=json.loads((stock/'inputs.json').read_bytes());need(h(stock/'tail.cpp')==ct['tail_observer_sha256']==sp['tail.cpp'] and T['review'](guest,oracle,stock)==gold and all(h(R['ROOT']/'tests'/n)==sp[n] for n in F['PAIR']['HARNESS']),'wrong snapshots, oracle, firmware or observer')
    refs={}
    for seed in SEEDS:
        refs[seed]=T['oracle'](oracle/('oracle-'+seed),seed);x=R['inspect'](control,seed,refs[seed],gold['results'][seed],stock);expected=ct['results'][seed];need(all(x[k]==v for k,v in expected.items()) and x['candidate_minus_stock_cycles']==[0]*8,'comparison tail did not reproduce');need(F['hashes']({k:short/(seed+'.'+k) for k in ('events','uart','pc')})==sr['results'][seed]['evidence_sha256'],'different confirmed short capture')
    return obj,refs,gold,ct,dict(physical_candidate_sha256=rec['candidate_sha256'],control_sha256=rec['base_sha256'],elf_sha256=h(elf),short_inputs_sha256=sr['candidate_inputs_sha256'],tail_control_sha256=h(control/'result.json'),tail_observer_sha256=sp['tail.cpp'],stock_tail_inputs_sha256=R['STOCK_PINS'],object_sha256=objects,translation_sha256=h(obj/'VChipTop__verFiles.dat'),verilator_sha256=F['VERILATOR'])

def execute(mode,args,out):
    base,kit,short,tools,elf,guest,oracle,stock,control=args;obj,refs,gold,ct,bound=bind(*args);env=F['tool_env'](tools);exe=out/'model';cpp=out/'tail.cpp'
    if mode=='run':
        F['owned_output'](out,kit,[*args,HERE,R['ROOT']/'tests',R['ROOT']/'docs']);out.mkdir(mode=0o700);cpp.write_bytes((stock/'tail.cpp').read_bytes());need(h(cpp)==bound['tail_observer_sha256'],'observer drift');F['LINK'](cpp,exe,obj,tools/'share/verilator/include',env=env);F['write'](out/'bound.json',dict(bound,model_sha256=h(exe)))
    def check():need(json.loads((out/'bound.json').read_bytes())==dict(bound,model_sha256=h(exe)) and h(cpp)==bound['tail_observer_sha256'] and h(exe) not in (ct['tail_model_sha256'],h(short/'model'),h(stock/'model')),'mismatched link or observer')
    check();rows={}
    for seed in SEEDS:
        ref=refs[seed]
        if mode=='run':
            ram=guest/seed/'replay'
            with (out/(seed+'.events')).open('xb') as ev,(out/(seed+'.uart')).open('xb') as uart:subprocess.run([exe,ram/'mem.bin',ram/'prefix.frame',str(ref['dynamic_instructions']),out/(seed+'.pc')],cwd=out,env=env,stdout=uart,stderr=ev,timeout=1800,check=True)
        x=R['inspect'](out,seed,ref,gold['results'][seed],stock);prev=ct['results'][seed];need(all(x['evidence_sha256'][k]==prev['evidence_sha256'][k] for k in ('pc','uart')) and x['user_window_instructions']==prev['user_window_instructions'],'tail PC or final state differs from four-file design');deltas=[a-b for a,b in zip(x['by_round_cycles'],prev['by_round_cycles'])];before=prev['user_window_cycles'];after=x['user_window_cycles'];need(len(deltas)==8 and sum(deltas)==after-before,'bad eight-round timing accounting');rows[seed]=dict(reference_cycles=before,candidate_cycles=after,delta_cycles=after-before,delta_by_round=deltas,by_round_reference=prev['by_round_cycles'],by_round_candidate=x['by_round_cycles'],architectural_instructions=x['user_window_instructions'],ordered_pc_sha256=x['ordered_pc_sha256'],identical_pc_and_uart=True,frequency_ratio_to_break_even=str((Decimal(after)/Decimal(before)).quantize(Decimal('0.000001'))),evidence_sha256=x['evidence_sha256']);print('ARCHITECTURAL_TAIL_MATCH_'+seed,flush=True)
    if mode=='run':need(bind(*args)[-1]==bound,'tail inputs changed during run');check()
    r=dict(scope='One RTL snapshot per seed, rounds 23993..24000 inclusive. Both queues keep ordinary wakeup; only early load wake into the integer issue queue is disabled. Not 24,000 consecutive RTL rounds, timing, or board throughput.',first_round=23993,last_round=24000,qemu_only_full_24000_crcfinal=ct['qemu_only_full_24000_crcfinal'],**bound,tail_model_sha256=h(exe),results=rows)
    if mode=='run':F['write'](out/'result.json',r)
    else:need(json.loads((out/'result.json').read_bytes())==r,'tail result does not reproduce')
    print(json.dumps(rows,indent=2),flush=True)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('mode',choices=('run','review'))
    for n in ('base','kit','short','tools','elf','guest','oracle','stock','control','out'):ap.add_argument(n,type=Path)
    a=ap.parse_args();need(not a.out.is_symlink(),'symlink output');execute(a.mode,[v.resolve(strict=True) for k,v in vars(a).items() if k not in ('mode','out')],a.out.resolve())
