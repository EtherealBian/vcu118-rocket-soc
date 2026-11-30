#!/usr/bin/env python3
"""Replay the 23993..24000 user-state window on the exact four-file candidate under implementation."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess

HERE=Path(__file__).resolve().parent
R=runpy.run_path(str(HERE/'test-mega-recovery-tail.py')); F,T,need=R['F'],R['T'],R['need']; h,doc=F['digest'],F['doc']; SEEDS=tuple(T['SEEDS'])


def short_objects(physical,kit,short,tools):
    rec=doc('perf-mega175-timing-replay.json');candidate=doc('perf-mega175-timing-pair.json')['candidate_sha256']; lock=short/'inputs.json';obj=short/'obj';need(h(lock)==rec['inputs_sha256'] and json.loads((short/'result.json').read_bytes())==rec,'wrong earlier short-window measurement')
    pins=json.loads(lock.read_bytes());need(rec['candidate_sha256']==h(physical/'CANDIDATE.sha256')==h(kit/'CANDIDATE.sha256')==pins['CANDIDATE.sha256']==candidate,'physical/compiled design mismatch');need(R['L']['R']['I']['seals'](kit)==R['L']['R']['I']['seals'](physical),'different source members');F['check_translation'](kit,obj)
    ids=F['hashes']({k:obj/k for k in (*F['DESIGN'][1:],*F['RUNTIME'])});need(ids=={k:pins[k] for k in ids} and pins['model']==h(short/'model')==rec['model_sha256'],'wrong linked model or compilation objects');tools_id=h(tools/'bin/verilator_bin');need(tools_id==F['VERILATOR'] and json.loads((short/'build.json').read_bytes())==dict(translator_sha256=tools_id,kit_sha256=candidate,objects=ids,build_log_sha256=h(short/'build.log')),'wrong build provenance')
    for seed in SEEDS:
        need({k:h(short/(seed+'.'+k)) for k in ('events','uart','pc')}==rec['results'][seed]['evidence_sha256'],'different short-window source artifacts')
    return obj,dict(physical_kit_sha256=candidate,short_inputs_sha256=h(lock),verilator_sha256=tools_id,object_sha256=ids,translation_sha256=h(obj/'VChipTop__verFiles.dat'),top_header_sha256=h(obj/'VChipTop.h'))


def inputs(physical,kit,short,tools,elf,guest,oracle,stock,recovery):
    obj,bound=short_objects(physical,kit,short,tools);base=doc('perf-strict-target-tail.json');prior=doc('perf-mega175-recovery-tail.json');lock=stock/'inputs.json';need(h(elf)==base['elf_sha256']==prior['elf_sha256']==T['FULL']['W']['ELF'] and h(lock)==R['STOCK_PINS']==prior['stock_inputs_sha256'],'different strict ELF or reference inputs');pins=json.loads(lock.read_bytes());need(T['review'](guest,oracle,stock)==base,'archived QEMU fences or reference RTL diverged')
    need(json.loads((recovery/'result.json').read_bytes())==prior and h(recovery/'model')==prior['model_sha256'] and h(stock/'tail.cpp')==h(recovery/'tail.cpp')==pins['tail.cpp']==prior['observer_sha256'],'wrong reference model/observer');need(all(h(R['ROOT']/'tests'/n)==pins[n] for n in F['PAIR']['HARNESS']),'changed harness headers')
    refs={};snap={}; crcs={}
    for seed in SEEDS:
        refs[seed]=T['oracle'](oracle/('oracle-'+seed),seed);row=R['inspect'](recovery,seed,refs[seed],base['results'][seed],stock);need(row==prior['results'][seed],'reference tail no longer reproduces');snap[seed]={n:pins[seed+'/'+n] for n in ('mem.bin','prefix.frame','in.json','out.json','tail8.pcs')};crcs[seed]=base['results'][seed]['guest_full_run_crcfinal']
    bound.update(elf_sha256=h(elf),short_control_sha256=doc('perf-mega175-timing-replay.json')['control_sha256'],stock_tail_inputs_sha256=h(lock),reference_tail_model_sha256=h(recovery/'model'),tail_observer_sha256=h(stock/'tail.cpp'),capture_sha256=snap,full_guest_uart_sha256=pins['guest.uart']);return obj,bound,base,prior,refs,crcs


def execute(mode,args,out):
    physical,kit,short,tools,elf,guest,oracle,stock,recovery=args
    obj,bound,base,prior,refs,crcs=inputs(*args);cpp=out/'tail.cpp';exe=out/'model';env=F['tool_env'](tools)
    if mode=='run':
        F['owned_output'](out,kit,[*args,HERE,R['ROOT']/'docs',R['ROOT']/'tests']);out.mkdir(mode=0o700)
        cpp.write_bytes((stock/'tail.cpp').read_bytes());need(h(cpp)==bound['tail_observer_sha256'],'observer changed before link');F['LINK'](cpp,exe,obj,tools/'share/verilator/include',env=env)
        need(h(exe) not in (h(short/'model'),h(stock/'model'),prior['model_sha256']),'unexpected reused executable');F['write'](out/'bound.json',dict(bound,tail_model_sha256=h(exe)));print('QUALIFIED_FOUR_FILE_TAIL',flush=True)
    def verify_binding():
        need(h(cpp)==bound['tail_observer_sha256'] and h(exe) not in (h(short/'model'),h(stock/'model'),prior['model_sha256']) and json.loads((out/'bound.json').read_bytes())==dict(bound,tail_model_sha256=h(exe)),'mixed tail input or executable')
    verify_binding();rows={}
    for seed in SEEDS:
        ref=refs[seed]
        if mode=='run':
            ram=guest/seed/'replay'
            with (out/(seed+'.uart')).open('xb') as uart,(out/(seed+'.events')).open('xb') as ev:
                subprocess.run([exe,ram/'mem.bin',ram/'prefix.frame',str(ref['dynamic_instructions']),out/(seed+'.pc')],cwd=out,env=env,stdout=uart,stderr=ev,check=True,timeout=1800)
        row=R['inspect'](out,seed,ref,base['results'][seed],stock);need(row==prior['results'][seed] and row['candidate_minus_stock_cycles']==[0]*8,'timing candidate changes an event, commit, terminal state or round cycle');rows[seed]={k:v for k,v in row.items() if k not in ('guest_full_run_crcfinal','candidate_minus_stock_cycles')};print('MATCHED_'+seed,flush=True)
    if mode=='run':need(bound==inputs(*args)[1],'reference changed during replay');verify_binding()
    result=dict(scope='Four-file candidate ChipTop, two Sv39 user-state snapshots, rounds 23993..24000 only. External behavioral RAM and cold microarchitecture on entry; no full 24000-round RTL run, board performance or timing closure.',first_round=23993,last_round=24000,same_cycles_and_bytes_as_recovery=True,qemu_only_full_24000_crcfinal=crcs,**bound,tail_model_sha256=h(exe),results=rows)
    if mode=='run':F['write'](out/'result.json',result)
    else:need(result==json.loads((out/'result.json').read_bytes()),'saved review mismatch')
    print('TAIL_REVIEWED_NO_BOARD_SCORE',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=('run','review'))
    for n in ('physical','kit','short','tools','elf','guest','oracle','stock','recovery','out'):p.add_argument(n,type=Path)
    a=p.parse_args();need(not a.out.is_symlink(),'symlink output');execute(a.mode,[v.resolve(strict=True) for n,v in vars(a).items() if n not in ('mode','out')],a.out.resolve())
