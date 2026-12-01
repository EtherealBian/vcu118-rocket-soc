#!/usr/bin/env python3
"""Check both strict CoreMark user-mode RTL windows on the exact physical timing-pair sources."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess

HERE=Path(__file__).resolve().parent
R=runpy.run_path(str(HERE/'test-mega-recovery-fullcore.py'));F=R['F'];need,h,doc=R['need'],R['h'],R['doc']

def execute(mode,kit,control,guest,elf,vt,out,followon=False,segmented=False,fp_writeback=False):
    ref=doc('perf-mega175-timing-pair.json');old=doc('perf-mega175-recovery-fullcore.json'); gold=doc('perf-strict-user-window.json'); matched=doc('perf-strict-user-lvt.json')
    profiles=[name for enabled,name in ((followon,'perf-mega175-busy-followon.json'),(segmented,'perf-mega175-segmented-branch-kit.json'),(fp_writeback,'perf-mega175-fp-writeback-kit.json')) if enabled]
    need(len(profiles)<=1,'ambiguous follow-on profile')
    if profiles:
        ref=doc(profiles[0]);old=doc('perf-mega175-timing-replay.json');need(ref['base_sha256']==old['candidate_sha256'],'not the paired full-core control')
    need(h(kit/'CANDIDATE.sha256')==ref['candidate_sha256'] and len(R['I']['seals'](kit))==589,'wrong candidate physical inputs')
    need(h(vt/'bin/verilator_bin')==F['VERILATOR'] and h(elf)==old['elf_sha256']==gold['elf_sha256'],'wrong executable or tool')
    need(json.loads((control/'result.json').read_bytes())==old and h(control/'inputs.json')==old['inputs_sha256'],'wrong recovery comparison')
    base=dict(evidence=matched['evidence'],results=matched['matched_windows'],hashes=json.loads((control/'inputs.json').read_bytes()))
    for seed in R['SEEDS']:need(R['check_window'](seed,F['read_raw'](control,seed),base,gold)==old['results'][seed],'unreproducible control window')
    obj=out/'obj'
    if mode=='run':
        F['owned_output'](out,kit,[kit,control,guest,elf,vt,HERE,F['ROOT']/'tests']);out.mkdir(mode=0o700)
        print('START_SERIAL_NEW_CHIPTOP',flush=True);F['write'](out/'build.json',F['build'](kit,obj,vt,out))
        need(F['hashes'](F['shared'](guest,obj))==matched['shared_inputs'],'changed stimulus or runtime')
        F['LINK'](F['ROOT']/'tests/mega_user_replay.cpp',out/'model',obj,vt/'share/verilator/include',env=F['tool_env'](vt)); pins=F['hashes'](F['paths_for'](kit,obj,out,guest));F['check_bindings'](pins,base);F['write'](out/'inputs.json',pins)
        for seed in R['SEEDS']:
            stim=guest/seed/'replay'; count=old['results'][seed]['arch_instructions']
            with (out/(seed+'.uart')).open('xb') as uart,(out/(seed+'.events')).open('xb') as ev:
                subprocess.run([out/'model',stim/'mem.bin',stim/'prefix.frame',str(count),out/(seed+'.pc')],cwd=out,env=F['tool_env'](vt),stdout=uart,stderr=ev,check=True,timeout=3600)
            R['check_window'](seed,F['read_raw'](out,seed),base,gold);print('CHECKED_'+seed,flush=True)
    F['check_translation'](kit,obj);pins=F['hashes'](F['paths_for'](kit,obj,out,guest));F['check_bindings'](pins,base)
    built=dict(translator_sha256=F['VERILATOR'],kit_sha256=ref['candidate_sha256'],objects={k:pins[k] for k in (*R['D'][1:],*R['RT'])},build_log_sha256=h(out/'build.log'))
    need(built==json.loads((out/'build.json').read_bytes()) and pins==json.loads((out/'inputs.json').read_bytes()),'model provenance changed')
    result=dict(scope='New timing-candidate ChipTop, two four-iteration user-state RTL replays. Not a reset-to-Linux test, routed timing or a board score.',candidate_sha256=ref['candidate_sha256'],control_sha256=ref['base_sha256'],elf_sha256=h(elf),model_sha256=pins['model'],inputs_sha256=h(out/'inputs.json'),results={s:R['check_window'](s,F['read_raw'](out,s),base,gold) for s in R['SEEDS']})
    if mode=='run':F['write'](out/'result.json',result)
    else:need(result==json.loads((out/'result.json').read_bytes()),'non-reproducible final review')
    print(json.dumps(result,indent=2))

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('mode',choices=['run','review'])
    for n in ('kit','control','guest','elf','verilator','out'):ap.add_argument(n,type=Path)
    group=ap.add_mutually_exclusive_group();group.add_argument('--busy-followon',action='store_true');group.add_argument('--segmented-b1',action='store_true');group.add_argument('--fp-writeback',action='store_true');a=ap.parse_args();execute(a.mode,*(p.resolve(strict=True) for p in (a.kit,a.control,a.guest,a.elf,a.verilator)),a.out.resolve(),a.busy_followon,a.segmented_b1,a.fp_writeback)
