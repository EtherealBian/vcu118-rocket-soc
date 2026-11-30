#!/usr/bin/env python3
"""A/B the confirmed-load integer issue option on the same four-wide strict ELF windows."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import runpy
import subprocess

HERE=Path(__file__).resolve().parent
A=runpy.run_path(str(HERE/'prepare-mega-confirmed-int.py'));R=runpy.run_path(str(HERE/'test-mega-recovery-fullcore.py'));F=R['F'];need=R['need'];h=F['digest'];doc=F['doc']

def run(mode,base,kit,control,guest,elf,vt,out):
    expected=doc('perf-mega175-confirmed-int.json');need(A['assemble'](base,kit,True)==expected,'unqualified candidate');old=doc('perf-mega175-timing-replay.json');strict=doc('perf-strict-user-window.json');prior=doc('perf-strict-user-lvt.json');need(old['candidate_sha256']==expected['base_sha256'] and old['elf_sha256']==strict['elf_sha256']==h(elf) and h(vt/'bin/verilator_bin')==F['VERILATOR'],'wrong control or tool')
    pins0=json.loads((control/'inputs.json').read_bytes());need(h(control/'inputs.json')==old['inputs_sha256'] and json.loads((control/'result.json').read_bytes())==old and h(control/'model')==old['model_sha256']==pins0['model'],'wrong reference realization');basewin=dict(hashes=pins0,results=prior['matched_windows'],evidence=prior['evidence']);need(all(R['check_window'](s,F['read_raw'](control,s),basewin,strict)==old['results'][s] for s in R['SEEDS']),'four-file control did not reproduce');obj=out/'obj';env=F['tool_env'](vt)
    if mode=='run':
        F['owned_output'](out,kit,[base,kit,control,guest,elf,vt,HERE]);out.mkdir(mode=0o700);print('START_NEW_INT_ONLY_CHIPTOP',flush=True);F['write'](out/'build.json',F['build'](kit,obj,vt,out));need(F['hashes'](F['shared'](guest,obj))==prior['shared_inputs'],'different snapshot or runtime')
        F['LINK'](F['ROOT']/'tests/mega_user_replay.cpp',out/'model',obj,vt/'share/verilator/include',env=env);pins=F['hashes'](F['paths_for'](kit,obj,out,guest));F['check_bindings'](pins,basewin);F['write'](out/'inputs.json',pins)
        for seed in R['SEEDS']:
            path=guest/seed/'replay';count=old['results'][seed]['arch_instructions']
            with (out/(seed+'.uart')).open('xb') as u,(out/(seed+'.events')).open('xb') as e:subprocess.run([out/'model',path/'mem.bin',path/'prefix.frame',str(count),out/(seed+'.pc')],cwd=out,env=env,stdout=u,stderr=e,check=True,timeout=1800)
            F['compare'](seed,F['read_raw'](out,seed),basewin,strict['results'][seed]);print('ARCHITECTURAL_WINDOW_MATCHED_'+seed,flush=True)
    F['check_translation'](kit,obj);pins=F['hashes'](F['paths_for'](kit,obj,out,guest));F['check_bindings'](pins,basewin);want=dict(translator_sha256=F['VERILATOR'],kit_sha256=expected['candidate_sha256'],objects={k:pins[k] for k in (*R['D'][1:],*R['RT'])},build_log_sha256=h(out/'build.log'));need(want==json.loads((out/'build.json').read_bytes()) and pins==json.loads((out/'inputs.json').read_bytes()),'object lineage drift');rows={}
    for seed in R['SEEDS']:
        x=F['compare'](seed,F['read_raw'](out,seed),basewin,strict['results'][seed]);before=old['results'][seed]['cycles'];after=x['candidate_window']['user_window_cycles'];need(sum(x['stock_cycles'])==before and sum(x['candidate_cycles'])==after,'round accounting');rows[seed]=dict(reference_cycles=before,candidate_cycles=after,delta_cycles=after-before,by_round_reference=x['stock_cycles'],by_round_candidate=x['candidate_cycles'],delta_by_round=x['candidate_minus_stock_cycles'],architectural_instructions=x['candidate_window']['user_window_instructions'],identical_pc_and_uart=True,frequency_ratio_to_break_even=str((Decimal(after)/Decimal(before)).quantize(Decimal('0.000001'))),evidence_sha256=x['candidate_evidence_sha256'])
    need(A['assemble'](base,kit,True)==expected,'inputs changed during run');result=dict(scope='One four-round user-state snapshot per seed; confirmed-load integer queue vs the four-file reference. Cycle ratio is NOT Fmax, STA or a board score.',candidate_sha256=expected['candidate_sha256'],control_sha256=expected['base_sha256'],elf_sha256=h(elf),control_inputs_sha256=old['inputs_sha256'],candidate_inputs_sha256=h(out/'inputs.json'),model_sha256=pins['model'],results=rows)
    if mode=='run':F['write'](out/'result.json',result)
    else:need(result==json.loads((out/'result.json').read_bytes()),'comparison changed')
    print(json.dumps(rows,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=('run','review'))
    for n in ('base','kit','control','guest','elf','vt','out'):p.add_argument(n,type=Path)
    a=p.parse_args();need(not a.out.is_symlink(),'symlink result');run(a.mode,*(v.resolve(strict=True) for k,v in vars(a).items() if k not in ('out','mode')),a.out.resolve())
