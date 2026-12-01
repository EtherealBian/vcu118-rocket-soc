#!/usr/bin/env python3
"""Exercise both physical designs' full ChipTop models on a pinned integer/FP ROM UART payload."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE=Path(__file__).resolve().parent;ROOT=HERE.parent;sys.path.insert(0,str(HERE))
from uart_frame import encode
R=runpy.run_path(str(HERE/'test-mega-recovery-fullcore.py'));F=R['F'];need,h,doc=R['need'],R['h'],R['doc'];SEALS=R['I']['seals'];ROM=runpy.run_path(str(HERE/'review-clocked-rom-link.py'));PREP=runpy.run_path(str(HERE/'prepare-mega-fp-writeback.py'))

def qualify(kit,previous,role,vt):
    ref=doc('perf-mega175-timing-pair.json' if role=='control' else 'perf-mega175-fp-writeback-kit.json');lock=previous/'inputs.json';short=json.loads((previous/'result.json').read_bytes());obj=previous/'obj';pins=json.loads(lock.read_bytes());ident=h(kit/'CANDIDATE.sha256');need(ident==ref['candidate_sha256']==short['candidate_sha256']==pins['CANDIDATE.sha256'] and h(lock)==short['inputs_sha256'] and h(previous/'model')==pins['model']==short['model_sha256'],'wrong short model or kit');need(len(SEALS(kit))==589,'incomplete kit');F['check_translation'](kit,obj);need(short['results']==doc('perf-mega175-timing-replay.json')['results'],'short regression has not matched baseline');ids=F['hashes']({k:obj/k for k in (*R['D'][1:],*R['RT'])});need(all(pins[k]==v for k,v in ids.items()) and h(vt/'bin/verilator_bin')==F['VERILATOR'],'changed objects or translator');built={'translator_sha256':F['VERILATOR'],'kit_sha256':ident,'objects':ids,'build_log_sha256':h(previous/'build.log')};need(json.loads((previous/'build.json').read_bytes())==built,'changed build receipt');return obj,dict(kit_sha256=ident,short_input_sha256=h(lock),objects_sha256=ids,translation_sha256=h(obj/'VChipTop__verFiles.dat'))

def run(mode,base,bshort,cand,cshort,vt,fixtures,out):
    fp=doc('perf-mega175-regfile-chiptop.json');reference=doc('perf-mega175-timing-replay.json');need(PREP['assemble'](base,cand,True)==doc('perf-mega175-fp-writeback-kit.json'),'not the targeted FP modification');need(json.loads((bshort/'result.json').read_bytes())==reference,'wrong four-file baseline');shared=doc('perf-strict-user-lvt.json')['shared_inputs'];harness=ROOT/'tests/rom_link.cpp';need(h(harness)==fp['sources']['pin_harness'] and all(h(ROOT/'tests'/n)==v for n,v in shared.items() if n.endswith(('.hpp','.cpp'))),'pin observer changed');
    for n in ('good','wrong'):
        want=fp['fixtures'][n];need(all(h(fixtures/(n+'.'+ext))==want[k] for ext,k in [('elf','elf_sha256'),('bin','payload_sha256'),('frame','frame_sha256')]) and encode((fixtures/(n+'.bin')).read_bytes())==(fixtures/(n+'.frame')).read_bytes(),'wrong payload or UART CRC')
    expected=(fixtures/'good.bin').read_bytes();wrong=(fixtures/'wrong.bin').read_bytes();idx=fp['controlled_change']['payload_offset'];need(idx==320 and expected[idx:idx+4]==(0x10800313).to_bytes(4,'little') and wrong==expected[:idx]+(0x10900313).to_bytes(4,'little')+expected[idx+4:],'not the specific expected-result mutant');env=F['tool_env'](vt);models={};paths={};
    for role,k,short in [('control',base,bshort),('pending',cand,cshort)]:
        obj,r=qualify(k,short,role,vt);models[role]=r;paths[role]=obj
    need(models['control']['objects_sha256'][R['D'][1]]!=models['pending']['objects_sha256'][R['D'][1]],'same model archive');
    if mode=='run':
        F['owned_output'](out,cand,[base,bshort,cand,cshort,vt,fixtures,ROOT/'tests',HERE]);out.mkdir(mode=0o700)
    results={}
    for role in ('pending','control'):
        exe=out/(role+'-pin');obj=paths[role]
        if mode=='run':F['LINK'](harness,exe,obj,vt/'share/verilator/include',env=env)
        models[role]['pin_model_sha256']=h(exe);results[role]={}
        for n in ('good','wrong'):
            stem=out/(role+'-'+n);o=stem.with_suffix('.stdout');e=stem.with_suffix('.stderr');code=stem.with_suffix('.rc');
            if mode=='run':
                with o.open('xb') as so,e.open('xb') as se:p=subprocess.run([exe,'175',fixtures/(n+'.frame'),'single'],cwd=out,env=env,stdout=so,stderr=se,timeout=3600)
                code.write_bytes((str(p.returncode)+'\n').encode())
            if n=='good':need(code.read_text()=='0\n' and not e.read_bytes(),'valid image failed');results[role][n]=ROM['read_pass'](o.read_text(),'single',fp['fixtures'][n]['frame_bytes'],1519)
            else:need(code.read_text()=='1\n' and not o.read_bytes() and e.read_bytes()==b'unexpected UART byte\n','negative did not fail from the expected checker');results[role][n]='expected wrong response rejected'
            print('CHECKED_PIN_'+role+'_'+n,flush=True)
    need(models['control']['pin_model_sha256']!=models['pending']['pin_model_sha256'] and results['control']==results['pending'],'pin model or output cycles do not distinguish/match');result=dict(scope='Separate reset-to-UART integer/FP bare-metal probe on two physical-source ChipTops, behavioral external memory. Not Linux, FPGA serial, memory timing or CoreMark/s.',observer_sha256=h(harness),fixtures=fp['fixtures'],single_expected_immediate_offset=idx,models=models,results=results)
    if mode=='run':F['write'](out/'result.json',result)
    else:need(result==json.loads((out/'result.json').read_bytes()),'saved pin comparison differs')
    print(json.dumps(results,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=['run','review'])
    for k in ('base','base_short','candidate','candidate_short','verilator','fixtures','out'):p.add_argument(k,type=Path)
    a=p.parse_args();need(not a.out.is_symlink(),'symlink output');run(a.mode,*(p.resolve(strict=True) for k,p in vars(a).items() if k not in ('out','mode')),a.out.resolve())
