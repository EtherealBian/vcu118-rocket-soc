#!/usr/bin/env python3
"""Materialize a separate 5th-leaf kit for regression; never edit the active 175 MHz build."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil

HERE=Path(__file__).resolve().parent
B=runpy.run_path(str(HERE/'run-mega-busy-boundary.py')); need=B['need']; seals=runpy.run_path(str(HERE/'verify-mega-impl-inputs.py'))['seals']

def assemble(base,out,check):
    doc=lambda n:json.loads((HERE.parent/'docs'/n).read_bytes());r=doc('perf-mega175-busy-boundary-routed.json');proof=doc('perf-mega175-deferred-busy.json');files,_=B['sources'](base);changed='rtl/RenameBusyTable.sv';original=seals(base)
    need(len(original)==589 and r['input_registers']==169 and r['read_registers']==8,'wrong scope');case=r['cases']['direct_reads'];m=case['metrics'];need(m['state']=='Routed' and m['fully_routed_nets']>0 and r['comparison']['fast_launches_better']==32 and len(case['chain'])==3,'not the measured local candidate')
    new=sha256(files['direct_reads.sv']).hexdigest(); need(new==proof['derived_table_sha256']['direct_reads']==r['inputs_sha256']['direct_reads.sv'] and original[changed]==r['inputs_sha256']['stock.sv'],'different physical transformation');expected={**original,changed:new}; lock=''.join(f'{v}  {k}\n' for k,v in sorted(expected.items())).encode('ascii')
    need(not out.is_symlink(),'symlink output');out=out.resolve();need(base!=out and base not in out.parents and out not in base.parents,'overlapping inputs')
    if not check:
        need(not out.exists(),'fresh destination required');shutil.copytree(base,out);(out/changed).write_bytes(files['direct_reads.sv']);(out/'CANDIDATE.sha256').write_bytes(lock)
    need((out/'CANDIDATE.sha256').read_bytes()==lock and seals(out)==expected and {k for k in expected if expected[k]!=original[k]}=={changed},'unexpected kit delta')
    result=dict(scope='Separate one-leaf change to the four-file timing candidate for validation. No new SoC implementation or board measurement.',base_sha256=proof['base_kit_sha256'],candidate_sha256=sha256(lock).hexdigest(),sealed_members=len(expected),ordered_hdl=len((out/'sources.f').read_text().splitlines()),sources_f_sha256=expected['sources.f'],changed={changed:new},routed_cut_dcp_sha256=case['chain'][-1]['checkpoint_sha256']);need(result['ordered_hdl']==549,'incomplete design');return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('base',type=Path);p.add_argument('candidate',type=Path);p.add_argument('--check-only',action='store_true');a=p.parse_args();print(json.dumps(assemble(a.base.resolve(strict=True),a.candidate.absolute(),a.check_only),indent=2))
