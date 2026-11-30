#!/usr/bin/env python3
"""Reject a predictor-correct but architecturally wrong returned address on the real ALU equations."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;J=runpy.run_path(str(HERE/'test-mega-jalr-predicate.py'));A=J['A'];X=J['X'];S=J['S'];need,one,only,h=J['need'],J['one'],J['only'],J['h']

def run(kit,proof,y,out):
    r=json.loads((proof/'result.json').read_bytes());need(h((kit/'CANDIDATE.sha256').read_bytes())==r['segmented_kit_sha256'] and h(y.read_bytes())==r['yosys_sha256'] and not out.exists() and all(out!=p and p not in out.parents and out not in p.parents for p in (kit,proof)),'wrong input or target');out.mkdir(mode=0o700);old=(kit/'rtl/ALUUnit.sv').read_bytes().decode();both=J['derive'](old,'both');need(h(both.encode())==r['derived_alu_sha256']['both'] and r['formals']['both']=='proved','not the proven ALU');line=only(r'^  wire vcu_jt_c39 = [^;]+;',both);bad=one(both,line,'  wire vcu_jt_c39 = (io_req_bits_rs1_data[38] & vcu_jadd_imm[38]) | ((io_req_bits_rs1_data[38] ^ vcu_jadd_imm[38]) & ~io_get_ftq_pc_next_pc[38]);');m=S['alu_miter'](old,bad,0);(out/'mutant.v').write_bytes(m.encode());proofs={}
    def sat(label,cmd,ok):
        (out/(label+'.ys')).write_text(cmd+'\n');p=out/(label+'.log');
        with p.open('xb') as fp:subprocess.run([y,'-Q','-T','-s',label+'.ys'],cwd=out,stdout=fp,stderr=subprocess.STDOUT,check=True,timeout=60)
        s=p.read_text();need((s.count('SAT proof finished - no model found: SUCCESS!'),s.count('SAT proof finished - model found: FAIL!'))==((1,0) if ok else (0,1)),label+' unexpected verdict');proofs[label]='proved' if ok else 'counterexample'
    start='read_verilog -noautowire mutant.v; hierarchy -check -top check; proc; flatten; opt; check -assert; sat -prove ';sat('prediction_alone',start+'same_miss 1 check',True);sat('all_changed_outputs',start+'same 1 check',False)
    rows=[];instances=[];outputs=('io_brinfo_mispredict','io_brinfo_jalr_target');intern=[]
    for label,src in [('g',old),('a',both),('w',bad)]:
        cut,inputs=A['alu'](src,0,returned=True);rows.append(one(cut,'module alu_core_0(','module v_'+label+'('));args={n:n for n in inputs};args.update({k:label+'_'+k for k in outputs});intern.extend(f'wire '+('[39:0] ' if 'target' in k else '')+args[k]+';' for k in outputs);instances.append(A['inst']('v_'+label,'u_'+label,args))
    conds={'io_req_bits_rs1_data':0,'io_req_bits_uop_ctrl_imm_sel':0,'io_req_bits_uop_imm_packed':1048575,'io_req_bits_uop_ctrl_br_type':8,'io_get_ftq_pc_next_pc':0,'io_get_ftq_pc_next_val':1,'io_get_ftq_pc_entry_cfi_idx_valid':1,'io_get_ftq_pc_entry_cfi_idx_bits':0,'io_req_bits_uop_pc_lob':0,'io_get_ftq_pc_entry_start_bank':0,'io_req_valid':1,'io_req_bits_kill':0,'io_req_bits_uop_br_mask':0,'io_req_bits_uop_is_jalr':1};need(set(conds)<=set(inputs),'unavailable witness input');rows+=['module demo('+', '.join([A['decl']('input',n,w) for n,w in sorted(inputs.items())]+['output ok'])+');',*intern,*instances,"assign ok = g_io_brinfo_mispredict & a_io_brinfo_mispredict & w_io_brinfo_mispredict & (g_io_brinfo_jalr_target==40'hfffffffffe) & (a_io_brinfo_jalr_target==40'hfffffffffe) & (w_io_brinfo_jalr_target==40'h7ffffffffe);endmodule",''];demo='\n'.join(rows);(out/'demo.v').write_bytes(demo.encode());cmd='read_verilog -noautowire demo.v; hierarchy -check -top demo; proc; flatten; opt; check -assert; sat '+' '.join(f'-set {n} {v}' for n,v in conds.items());sat('minus_one_predicted_zero',cmd+' -prove ok 1 demo',True);return dict(scope='Actual lane-0 prediction and returned target in binary logic. A deliberate mutant feeds a prediction-derived carry into the returned address. No board or timing result.',source_proof_sha256=h((proof/'result.json').read_bytes()),mutant_source_sha256=h(bad.encode()),directed_wrapper_sha256=h(demo.encode()),proofs=proofs,example=dict(rs1_hex='0',immediate=-1,predicted_pc_hex='0',mispredicted_in_all_three=True,correct_return_40b='fffffffffe',incorrect_return_40b='7ffffffffe'))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','proof','yosys','out'):p.add_argument(n,type=Path)
    a=p.parse_args();r=run(a.kit.resolve(strict=True),a.proof.resolve(strict=True),a.yosys.resolve(strict=True),a.out.resolve());(a.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['example']))
