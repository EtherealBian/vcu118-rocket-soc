#!/usr/bin/env python3
"""Prepare a separate physical kit for the verified merged-B1 / segmented-branch-arithmetic follow-on."""
import argparse
import json
from pathlib import Path
import runpy
import shutil

HERE=Path(__file__).resolve().parent;S=runpy.run_path(str(HERE/'test-mega-b1-alu-segments.py'));A=S['A'];X=A['X'];need=X['need'];h=X['h'];seals=X['B']['SEALS'];ROLE='arith8_merged'

def assemble(base,dst,check_only):
    base=base.resolve(strict=True);need(not dst.is_symlink(),'symlink output');dst=dst.resolve();need(base!=dst and base not in dst.parents and dst not in base.parents,'overlapping kits');orig=seals(base);src,slow,ps=X['proof_inputs'](base);record={n:(HERE.parent/'docs'/('perf-mega175-'+n+'.json')).read_bytes() for n in ('b1-cache-connected','b1-exec-feedback','b1-segmented-arithmetic','b1-segmented-clocked','b1-parent-clocked')};b,x,s,c,p=(json.loads(z) for z in record.values());sig=h((base/'CANDIDATE.sha256').read_bytes());need(sig==b['physical_base_sha256']==x['physical_kit_sha256']==s['physical_sha256']==c['physical_sha256']==p['base_sha256'],'different physical kit');need(s['closed_baseline_sha256']==h(record['b1-exec-feedback']) and x['downstream_result_sha256']==h(record['b1-cache-connected']) and c['proof_sha256']==h(record['b1-segmented-arithmetic']) and p['connected_result_sha256']==h(record['b1-cache-connected']),'mixed qualification chain');need(b['proofs']['merged_mis']=='equivalent_71_bits_after_edge' and x['proofs']['merged_mis']=={'step':'proved_71_bits','flush_then_step':'proved_71_bits'} and p['cases']['merged_mis']['synth']['samples']==3071 and p['correlated_init_proofs']['bad_init']=='counterexample','missing parent checks')
    core,regs=X['proposed'](src['BoomCore'],'merged_mis');lc,ins=X['join'](X['producer'](core,'merged_mis',regs),slow,ps);need(h(core.encode())==b['derived_core_sha256']['merged_mis'] and h(lc.encode())==b['connected_cuts_sha256']['merged_mis'],'different merged core');f=lambda n,v:S['derive'](n,v,True);new,_,_,orig_exec=A['system'](base,core,lc,ins,ps,alu_transform=f);need(h(new.encode())==s['connected_cut_sha256'][ROLE] and orig_exec==x['execution_sources_sha256'],'not the measured closed window');data={'rtl/BoomCore.sv':core.encode()}
    for name in S['UNITS']:
        path='rtl/'+name+'.sv';v=(base/path).read_bytes();choice='arith8' if name=='ALUUnit' else 'cmp8';d=f(name,v.decode()).encode();need(h(v)==orig[path]==orig_exec[name] and h(d)==s['derived_alu_sha256'][name][choice] and s['proofs'][choice+'-'+name]=='equivalent' and c['cases'][name]['comparisons']==4096,'unqualified ALU update');data[path]=d
    order=(base/'sources.f').read_text().splitlines();need(len(set(order))==len(order)==549 and set(data)<=set(order),'different HDL inventory');expected={**orig,**{k:h(v) for k,v in data.items()}};lock=''.join(f'{v}  {k}\n' for k,v in sorted(expected.items())).encode('ascii')
    if not check_only:
        need(not dst.exists(),'fresh candidate kit required');shutil.copytree(base,dst)
        for k,v in data.items():(dst/k).write_bytes(v)
        (dst/'CANDIDATE.sha256').write_bytes(lock)
    need((dst/'CANDIDATE.sha256').read_bytes()==lock and seals(dst)==expected and {k for k in orig if orig[k]!=expected[k]}==set(data),'unexpected source changes');return dict(scope='Separate same-cycle follow-on physical input only, from the four-file candidate. No full-device synthesis, routed timing, Linux boot or board validation for this variant.',base_sha256=sig,candidate_sha256=h(lock),sealed_members=len(expected),ordered_hdl=len(order),sources_f_sha256=expected['sources.f'],changed={k:expected[k] for k in sorted(data)},connected_alu_to_lsu_sha256=s['connected_cut_sha256'][ROLE])

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('base',type=Path);a.add_argument('candidate',type=Path);a.add_argument('--check-only',action='store_true');v=a.parse_args();print(json.dumps(assemble(v.base,v.candidate,v.check_only),indent=2))
