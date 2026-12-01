#!/usr/bin/env python3
"""Seal a fresh one-leaf follow-on; the running route stays on the unchanged four-file base."""
import argparse
import json
from pathlib import Path
import runpy
import shutil

HERE=Path(__file__).resolve().parent;F=runpy.run_path(str(HERE/'test-mega-fp-writeback-retime.py'));seals=runpy.run_path(str(HERE/'verify-mega-impl-inputs.py'))['seals'];need,h=F['need'],F['h'];KEY='rtl/regfile_128x65.sv'
def doc(n):return json.loads((HERE.parent/'docs'/('perf-mega175-'+n+'.json')).read_bytes())

def assemble(base,dest,check_only=False):
    base=base.resolve(strict=True);need(not dest.is_symlink(),'symlink output');dest=dest.resolve();need(base!=dest and dest not in base.parents and base not in dest.parents,'overlapping kits');old=seals(base);refs=doc('fp-writeback-proof');mapped=doc('fp-writeback-column'); src=F['inputs'](base);derived=F['derive'](src[F['LEAF']]).encode();need(refs['base_sha256']==h((base/'CANDIDATE.sha256').read_bytes()) and all(h(v.encode())==refs['source_sha256'][k] for k,v in src.items()) and h(derived)==refs['derived_leaf_sha256'],'wrong RTL materialization');need(mapped['source_proof_sha256']==h((HERE.parent/'docs/perf-mega175-fp-writeback-proof.json').read_bytes()) and mapped['cases']['pending']['max_levels']['late_valid']['reachable_capture_FFs']==1 and refs['proofs']['candidate']['step']=='equivalent','unverified leaf');rows=(base/'sources.f').read_text().splitlines();need(len(set(rows))==len(rows)==549 and rows.count(KEY)==1 and len(old)==589,'unexpected physical source set');expected={**old,KEY:h(derived)};lock=''.join(f'{v}  {k}\n' for k,v in sorted(expected.items())).encode('ascii')
    if not check_only:
        need(not dest.exists(),'new destination required');shutil.copytree(base,dest);(dest/KEY).write_bytes(derived);(dest/'CANDIDATE.sha256').write_bytes(lock)
    need(seals(dest)==expected and (dest/'CANDIDATE.sha256').read_bytes()==lock and {k for k in old if old[k]!=expected[k]}=={KEY},'unexpected source difference');return dict(scope='Isolated single-leaf follow-on, not the running four-file route. No new whole-chip STA or board result.',base_sha256=refs['base_sha256'],candidate_sha256=h(lock),changed={KEY:h(derived)},ordered_hdl=len(rows),sealed_members=len(expected),sources_f_sha256=expected['sources.f'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('base',type=Path);p.add_argument('dest',type=Path);p.add_argument('--check-only',action='store_true');a=p.parse_args();print(json.dumps(assemble(a.base,a.dest,a.check_only),indent=2))
