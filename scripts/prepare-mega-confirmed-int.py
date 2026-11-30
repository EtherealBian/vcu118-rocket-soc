#!/usr/bin/env python3
"""Isolate early-load wakeup only at the integer issue queue. Keep real completion and cancellation wiring."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import shutil

HERE=Path(__file__).resolve().parent
V=runpy.run_path(str(HERE/'verify-mega-impl-inputs.py'));seals=V['seals']
CORE='rtl/BoomCore.sv';BASE='90adcc9d3f92cc9528d2a27edb019344f1fc7f222700907df6c0a03008ad3faf';TOP='IssueUnitCollapsing_2';SLOT='VcuIntMissSlot'

def need(x,why):
    if not x:raise ValueError(why)
def digest(x):return sha256(x).hexdigest()
def single(p,s):
    hits=re.findall(p,s,re.M);need(len(hits)==1,'expected unique '+p[:70]);return hits[0]
def block(src,typ,name):return single(r'^  '+typ+' '+name+r' \(([\s\S]*?)^  \);',src)
def pin(b,p):return single(r'^\s*\.'+p+r'\s*\(([^;\n]+?)\),?\s*(?://.*)?$',b)

def qualify(core,alt):
    n='int_issue_unit';old=block(core,TOP,n);new=block(alt,TOP,n);mem=block(core,'IssueUnitCollapsing_1','mem_issue_unit');need(block(alt,'IssueUnitCollapsing_1','mem_issue_unit')==mem,'memory queue changed');restored=new
    for i in range(2):
        pv=f'io_spec_ld_wakeup_{i}_valid';w=f'io_lsu_spec_ld_wakeup_{i}_valid';need(pin(old,pv)==pin(mem,pv)==w and pin(new,pv)=="1'h0",'incorrect early qualifier')
        rx=r'(\.'+pv+r'\s*\()1\'h0(\))';restored,k=re.subn(rx,r'\g<1>'+w+r'\2',restored);need(k==1,'ambiguous qualifier')
        for p,s in [(f'io_spec_ld_wakeup_{i}_bits',f'io_lsu_spec_ld_wakeup_{i}_bits'),(f'io_wakeup_ports_{i}_valid',f'int_iss_wakeups_{i}_valid'),(f'io_wakeup_ports_{i}_bits_pdst',['_ll_wbarb_io_out_bits_uop_pdst','_memExeUnit_1_io_ll_iresp_bits_uop_pdst'][i])]:need(pin(old,p)==pin(new,p)==pin(mem,p)==s,'different result/wakeup binding')
        ret=['_ll_wbarb_io_out_valid','_memExeUnit_1_io_ll_iresp_valid'][i];need(single(r'^  wire\s+int_iss_wakeups_'+str(i)+r'_valid = ([^;]+);',core)==ret+f' & _iregfile_io_write_ports_{i}_wport_valid_T','confirmed response missing')
    need(pin(old,'io_ld_miss')==pin(new,'io_ld_miss')==pin(mem,'io_ld_miss')=='io_lsu_ld_miss','must not suppress miss itself');need(restored==old and alt.replace(new,restored,1)==core,'unexpected edit beyond the two qualifiers')

def derive(core):
    old=block(core,TOP,'int_issue_unit');b=old
    for i in range(2):
        expected=f'io_lsu_spec_ld_wakeup_{i}_valid';need(pin(b,f'io_spec_ld_wakeup_{i}_valid')==expected and b.count('('+expected+')')==1,'wrong source');b=b.replace('('+expected+')',"(1'h0)")
    need(core.count(old)==1,'ambiguous instance');alt=core.replace(old,b);qualify(core,alt);return alt

def assemble(base,out,check=False):
    base=base.resolve(strict=True);need(not out.is_symlink(),'symlink target');out=out.resolve();need(out!=base and out not in base.parents and base not in out.parents,'overlapping kit directories');sums=seals(base);need(digest((base/'CANDIDATE.sha256').read_bytes())==BASE and len(sums)==589,'wrong physical base');order=(base/'sources.f').read_text().splitlines();need(len(set(order))==len(order)==549 and set(order)=={n for n in sums if n.startswith('rtl/')},'incorrect source list')
    raw=(base/CORE).read_bytes().decode();v=derive(raw).encode();new={**sums,CORE:digest(v)};lock=''.join(f'{s}  {k}\n' for k,s in sorted(new.items())).encode('ascii');need(new[CORE]!=sums[CORE],'no change')
    if not check:
        need(not out.exists(),'require a fresh kit');shutil.copytree(base,out);(out/CORE).write_bytes(v);(out/'CANDIDATE.sha256').write_bytes(lock)
    need((out/'CANDIDATE.sha256').read_bytes()==lock and seals(out)==new and {n for n in new if new[n]!=sums[n]}=={CORE},'physical input drift')
    return dict(scope='Architectural timing tradeoff candidate inputs only. Both integer issue speculative load-valid inputs disabled; ordinary integer completion, memory queue early wake, and LSU miss/recovery retained. Not a same-cycle transform, synthesis or board result.',base_sha256=BASE,candidate_sha256=digest(lock),changed={CORE:new[CORE]},original_core_sha256=sums[CORE],ordered_hdl=len(order),sources_f_sha256=new['sources.f'],sealed_members=len(new),int_early_valids=0,mem_early_valids=2,ordinary_load_wakeup_channels_per_queue=2)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('base',type=Path);a.add_argument('candidate',type=Path);a.add_argument('--check-only',action='store_true');p=a.parse_args();print(json.dumps(assemble(p.base,p.candidate,p.check_only),indent=2))
