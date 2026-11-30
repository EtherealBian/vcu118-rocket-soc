#!/usr/bin/env python3
"""Evaluate direct JALR prediction checking without dropping the two actual returned-address capture stages."""
import argparse
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess

HERE=Path(__file__).resolve().parent;S=runpy.run_path(str(HERE/'test-mega-b1-alu-segments.py'));A=S['A'];X=S['X'];need,one,only,h=X['need'],X['one'],X['only'],X['h'];CASES=('segmented','compact_target','direct_check','both')


def upper(prefix,carry,lo):
    k=prefix;u='io_req_bits_rs1_data[63:39]';sign='vcu_jadd_imm[63]';row=[f'  wire {k}_up = ~{sign} & {carry};',f'  wire {k}_down = {sign} & ~{carry};',f'  wire {k}_keep = {sign} == {carry};'];zero=f"({k}_keep & ({u} == 25'h0)) | ({k}_up & ({u} == 25'h1FFFFFF)) | ({k}_down & ({u} == 25'h1))";ones=f"({k}_keep & ({u} == 25'h1FFFFFF)) | ({k}_up & ({u} == 25'h1FFFFFE)) | ({k}_down & ({u} == 25'h0))";return row+[f'  wire {k}_zero = {zero};',f'  wire {k}_ones = {ones};',f'  wire {k}_top = {k}_ones | (~{k}_zero & ~{lo});']

def derive(src,name):
    need(name in CASES and 'vcu_jchk_' not in src and 'vcu_jt_' not in src,'wrong input');anchor=only(r'^  wire\s+\[39:0\]\s+jalr_target = [^;]+;',src);need(anchor.strip().endswith("_jalr_target_xlen_T[38:0]} & 40'hFFFFFFFFFE;"),'unexpected target consumer');need(only(r'^  wire \[63:0\] vcu_jadd_imm = ([^;]+);',src).startswith('{{44{imm_xprlen_i30_20[0]}},'),'immediate high part is not sign replicated');rows=[];target=anchor
    if name in ('compact_target','both'):
        # bit 39 of the *old low* sum is equivalent as a carry source, but
        # compute the actual carry out of bit 38 in parallel with low sum bits.
        rows += ["  wire [7:0] vcu_jt_partial = {1'b0, io_req_bits_rs1_data[38:32]} + {1'b0, vcu_jadd_imm[38:32]};",'  wire vcu_jt_c39 = vcu_jt_partial[7] | ((&(io_req_bits_rs1_data[38:32] ^ vcu_jadd_imm[38:32])) & vcu_jadd_carry4);'];rows+=upper('vcu_jt','vcu_jt_c39','_jalr_target_xlen_T[38]');target="  wire [39:0] jalr_target = {vcu_jt_top, _jalr_target_xlen_T[38:1], 1'b0};"
    if name in ('direct_check','both'):
        pr='io_get_ftq_pc_next_pc';rows += [f'  wire [37:0] vcu_jchk_p = io_req_bits_rs1_data[38:1] ^ vcu_jadd_imm[38:1];',f'  wire [37:0] vcu_jchk_g = io_req_bits_rs1_data[38:1] & vcu_jadd_imm[38:1];',f'  wire [37:0] vcu_jchk_ci = vcu_jchk_p ^ {pr}[38:1];',f'  wire [37:0] vcu_jchk_co = vcu_jchk_g | (vcu_jchk_p & ~{pr}[38:1]);','  wire vcu_jchk_bit0carry = io_req_bits_rs1_data[0] & vcu_jadd_imm[0];','  wire vcu_jchk_low_ok = vcu_jchk_ci == {vcu_jchk_co[36:0], vcu_jchk_bit0carry};'];rows+=upper('vcu_jchk','vcu_jchk_co[37]',pr+'[38]');rows += [f'  wire vcu_jchk_ok = ~{pr}[0] & vcu_jchk_low_ok & ({pr}[39] == vcu_jchk_top);'];line=only(r'^  assign io_brinfo_mispredict = [^;]+;',src);src=one(src,line,one(line,pr+' != jalr_target','~vcu_jchk_ok'))
    return one(src,anchor,'\n'.join(rows+[target])) if rows else src


def synthetic_lemma(src):
    # The only premise used here: addend[63:39] is a repetition of its sign.
    # Keep all other bits arbitrary, which also covers the narrower real encoding.
    def rhs(n):return only(r'^  wire\s+(?:\[\d+:0\]\s+)?'+n+r' = ([^;]+);',src)
    rows=['module lemma(input [63:0] io_req_bits_rs1_data,input [38:0] lowimm,input signbit,input [39:0] io_get_ftq_pc_next_pc,output ok,output match_ok,output wrap_plus,output wrap_minus);', 'wire [63:0] vcu_jadd_imm={{25{signbit}},lowimm};','wire [63:0] _jalr_target_xlen_T=io_req_bits_rs1_data+vcu_jadd_imm;',"wire [32:0] low32={1'b0,io_req_bits_rs1_data[31:0]}+{1'b0,vcu_jadd_imm[31:0]};wire vcu_jadd_carry4=low32[32];"]
    for l in src.splitlines():
        l=l.partition('//')[0].strip()
        if re.fullmatch(r'wire\s+(?:\[\d+:0\]\s+)?vcu_j(?:chk|t)_\w+ = [^;]+;',l):rows.append(l)
    rows += ['wire [39:0] candidate='+rhs('jalr_target')+';',"wire [39:0] gold={((_jalr_target_xlen_T[63:39]==25'h0)||(&_jalr_target_xlen_T[63:39]))?_jalr_target_xlen_T[39]:~_jalr_target_xlen_T[38],_jalr_target_xlen_T[38:1],1'b0};",'assign match_ok=(vcu_jchk_ok == (io_get_ftq_pc_next_pc==gold));assign ok=match_ok & (candidate==gold);',"assign wrap_plus=(&io_req_bits_rs1_data[63:39]) & ~signbit & vcu_jt_c39 & vcu_jchk_ok; assign wrap_minus=(io_req_bits_rs1_data[63:39]==0) & signbit & ~vcu_jt_c39 & vcu_jchk_ok; endmodule",''];return '\n'.join(rows)


def graph(mod,ins,groups):
    pp=mod['ports'];need(set(pp)==set(ins)|{'observed','o','target_q1','target_q2'} and all(len(pp[k]['bits'])==w for k,w in ins.items()),'different mapping boundary');ip={b for k in ins for b in pp[k]['bits']};need(len(ip)==sum(ins.values()),'input alias');drive={};flops={};capture={};counts=Counter()
    for c in mod['cells'].values():
        typ=c['type'];counts[typ]+=1;p=c['connections'];io=c['port_directions']
        if typ=='FDRE':
            need(p['C']==pp['clock']['bits'] and p['Q'][0] not in flops and len(p['D'])==len(p['CE'])==len(p['R'])==1,'different FF/clock');q=p['Q'][0];flops[q]=p['D'][0];capture[q]=[b for n in ('D','CE','R') for b in p[n] if isinstance(b,int)];continue
        need(re.fullmatch(r'LUT[1-6]|MUXF[789]|INV|MUXCY|XORCY',typ),'unexpected cell '+typ);out=[b for n,bs in p.items() if io[n]=='output' for b in bs];need(len(out)==1 and out[0] not in drive,'multiple drivers');drive[out[0]]=[b for n,bs in p.items() if io[n]=='input' for b in bs]
    q1=pp['target_q1']['bits'];q2=pp['target_q2']['bits'];need(len(q1)==len(q2)==40 and q1[0]==q2[0]=='0' and len(set(q1[1:]+q2[1:]))==78 and all(b in flops for b in q1[1:]+q2[1:]),'did not retain two 39-bit target captures');need([flops[b] for b in q2[1:]]==q1[1:] and all(capture[b]==[flops[b]] for b in q2[1:]),'second target is not a one-clock copy');branch=set(flops)-set(q1)-set(q2);raw=pp['observed']['bits'];need(len(raw)==68 and set(raw[:28])<=branch and len(set(raw[:28]))==28,'lost binary lane state');allq=set(flops);dst={'branch_D':[d for q in branch for d in capture[q]],'target1_D':[d for q in q1[1:] for d in capture[q]],'target2_D':[flops[q] for q in q2[1:]],'cache0':pp['o']['bits'][0:1],'cache1':pp['o']['bits'][1:2],'miss':pp['o']['bits'][2:3]};roots={n:{b for k in ns for b in pp[k]['bits']} for n,ns in groups.items()};roots.update(branch_Q=branch,target1_Q=set(q1[1:]),all_nonclock_inputs=ip-set(pp['clock']['bits']));out={}
    for n,starts in roots.items():
        @lru_cache(None)
        def levels(b):
            if b in starts:return 0
            if b in ip or b in allq or b in ('0','1'):return -10000
            need(b in drive,'undriven node');return 1+max(levels(i) for i in drive[b])
        out[n]={}
        for k,bs in dst.items():
            d=max(levels(b) for b in bs);out[n][k]=None if d<0 else d
    return dict(primitive_counts=dict(sorted(counts.items())),b1_flops=len(branch),returned_address_flops=78,depth=out)


def proofs(old,derived,tool,write,sat):
    both=derived['both'];proof={}
    lem=synthetic_lemma(both);proof['general_signed_high_and_predicate']=sat('all-sign-ext',lem,'lemma','ok',True)
    for w in ('wrap_plus','wrap_minus'):
        lg=tool(w,f'read_verilog all-sign-ext.v; hierarchy -check -top lemma; proc; opt; sat -set {w} 1 -show {w} lemma');need(lg.count('SAT solving finished - model found:')==1,'missing wrap witness');proof[w]='reachable'
    for n,s in derived.items():
        write(n+'-ALUUnit.sv',s)
        if n!='segmented':proof[n]=sat('alu-'+n,S['alu_miter'](old,s,0),'check','same',True)
    for n,s in [('ignore_parity',one(both,'~io_get_ftq_pc_next_pc[0] & vcu_jchk_low_ok','vcu_jchk_low_ok')),('lose_carry0',one(both,'io_req_bits_rs1_data[0] & vcu_jadd_imm[0];',"1'b0;")),('wrong_upper_wrap',one(both,"vcu_jchk_up & (io_req_bits_rs1_data[63:39] == 25'h1FFFFFF)","vcu_jchk_up & (io_req_bits_rs1_data[63:39] == 25'h0)"))]:proof[n]=sat(n,S['alu_miter'](old,s,0),'check','same_miss',False)
    return proof

def run(base,kit,out,y,only_proof=False,proofdir=None,prepare_only=False):
    prev=X['doc']('b1-segmented-arithmetic');seal=X['doc']('segmented-branch-kit');need(h((kit/'CANDIDATE.sha256').read_bytes())==seal['candidate_sha256'] and h(y.read_bytes())==prev['yosys_sha256'] and h(Path(shutil.which('berkeley-abc')).read_bytes())==prev['abc_sha256'] and not out.exists() and all(out!=p and p not in out.parents and out not in p.parents for p in (base,kit)), 'wrong input or output');out.mkdir(mode=0o700);inputs={}
    for n in S['UNITS']:
        raw=(base/'rtl'/(n+'.sv')).read_bytes().decode();val=S['derive'](n,raw,True);need((kit/'rtl'/(n+'.sv')).read_bytes()==val.encode() and h(val.encode())==seal['changed']['rtl/'+n+'.sv'],'wrong ALU overlay');inputs[n]=val
    def write(n,s):(out/n).write_bytes(s.encode())
    reuse={}
    if proofdir:
        proofdir=proofdir.resolve(strict=True);need(not only_proof and out not in proofdir.parents and proofdir not in out.parents,'invalid prior proof input');receipt=json.loads((proofdir/'result.json').read_bytes());need(receipt['segmented_kit_sha256']==seal['candidate_sha256'] and receipt['yosys_sha256']==prev['yosys_sha256'],'wrong prior proof')
    def tool(n,cmd):
        write(n+'.ys',cmd+'\n');p=out/(n+'.log')
        if proofdir and not n.startswith(('map-','elab-')):
            mm=re.search(r'^read_verilog(?: -noautowire)? (\S+\.v);',cmd);need(mm and (out/mm[1]).read_bytes()==(proofdir/mm[1]).read_bytes() and (out/(n+'.ys')).read_bytes()==(proofdir/(n+'.ys')).read_bytes(),'changed solver source or arguments');logs=(proofdir/(n+'.log')).read_bytes();need(b'ERROR:' not in logs,'incomplete previous proof');p.write_bytes(logs);reuse[n]=h(logs);return logs.decode()
        with p.open('xb') as f:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=155)
        return p.read_text()
    def sat(k,src,top,prop,positive):
        write(k+'.v',src);log=tool(k,f'read_verilog -noautowire {k}.v; hierarchy -check -top {top}; proc; flatten; opt; check -assert; sat -prove {prop} 1 {top}');need((log.count('SAT proof finished - no model found: SUCCESS!'),log.count('SAT proof finished - model found: FAIL!'))==((1,0) if positive else (0,1)),'unexpected SAT decision: '+k);return 'proved' if positive else 'counterexample'
    old=inputs['ALUUnit'];derived={n:derive(old,n) for n in CASES};maps={};ids={};leaf={};proof=proofs(old,derived,tool,write,sat)
    if proofdir:need(proof==receipt['formals'] and {n:h(v.encode()) for n,v in derived.items()}==receipt['derived_alu_sha256'],'different regenerated proof')
    if only_proof:return dict(scope='Lane-0 functional proofs only; no physical or mapped timing result.',segmented_kit_sha256=seal['candidate_sha256'],derived_alu_sha256={k:h(v.encode()) for k,v in derived.items()},formals=proof,yosys_sha256=prev['yosys_sha256'])
    src,slow,ps=X['proof_inputs'](base);parent,regs=X['proposed'](src['BoomCore'],'merged_mis');joined,ins=X['join'](X['producer'](parent,'merged_mis',regs),slow,ps);need((kit/'rtl/BoomCore.sv').read_bytes()==parent.encode(),'different captured branch choice');lower,_,_,_=A['system'](base,parent,joined,ins,ps,alu_transform=lambda n,s:inputs[n]);need(h(lower.encode())==prev['connected_cut_sha256']['arith8_merged'],'not the prior closed branch cut')
    for n,s in derived.items():
        leaf[n]=h(s.encode())
        v,ext,groups,_=A['system'](base,parent,joined,ins,ps,alu_transform=lambda k,original:s if k=='ALUUnit' else inputs[k],returned=True);write(n+'.v',v);ids[n]=h(v.encode())
        if prepare_only:
            lg=tool('elab-'+n,f'read_verilog -noautowire {n}.v; hierarchy -check -top top; proc; check -assert');need('found and reported 0 problems.' in lg,'failed full return-path elaboration');continue
        lg=tool('map-'+n,f'read_verilog -noautowire {n}.v; hierarchy -check -top top; synth_xilinx -family xcup -nobram -nodram -flatten -top top; check -assert; write_json {n}.json');need(lg.count('Running ABC command: berkeley-abc -s -f')==1,'different mapper');maps[n]=graph(json.loads((out/(n+'.json')).read_bytes())['modules']['top'],ext,groups)
    return dict(scope=('Elaborated but not mapped. ' if prepare_only else 'Mapped, not routed. ')+'Exact lane-0 JALR predicate/returned-target comparison with both real target registers retained, in the four-ALU/B1/cache/LSU cut. Arbitrary two-state SAT; unplaced xcup primitive depths only, no device timing or board claim.',base_physical_kit_sha256=seal['base_sha256'],segmented_kit_sha256=seal['candidate_sha256'],baseline_lower_sha256=prev['connected_cut_sha256']['arith8_merged'],execution_results_and_original_b1_bits=71,observed_target_bits_each_clock=40,reused_sat_log_sha256=reuse,mapper_options=None if prepare_only else 'xcup -nobram -nodram; same for every case',external_data_bits=sum(ext.values())-1,formals=proof,derived_alu_sha256=leaf,cut_sha256=ids,mapping=maps,yosys_sha256=prev['yosys_sha256'],abc_sha256=prev['abc_sha256'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('four_file','segmented','out','yosys'):p.add_argument(n,type=Path)
    mode=p.add_mutually_exclusive_group();mode.add_argument('--proof-only',action='store_true');mode.add_argument('--prepare-only',action='store_true');p.add_argument('--reuse-proof',type=Path);a=p.parse_args();r=run(a.four_file.resolve(strict=True),a.segmented.resolve(strict=True),a.out.resolve(),a.yosys.resolve(strict=True),a.proof_only,a.reuse_proof,a.prepare_only);(a.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['formals']))
