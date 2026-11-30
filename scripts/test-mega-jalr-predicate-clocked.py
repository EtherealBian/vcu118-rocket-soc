#!/usr/bin/env python3
"""Check full JALR ALUs, true and false FTQ predictions, and the two actual registered returns."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;V=runpy.run_path(str(HERE/'test-mega-jalr-predicate.py'));A=V['A'];S=V['S'];X=V['X'];need,one,h=V['need'],V['one'],V['h']

def target_pipe(core,wrapper,alu):
    need(A['conn'](X['node'](core,'ALUExeUnit_2','alu_exe_unit'),'io_brinfo_jalr_target')=='_alu_exe_unit_io_brinfo_jalr_target' and A['conn'](X['node'](wrapper,'ALUUnit','ALUUnit'),'io_brinfo_jalr_target')=='io_brinfo_jalr_target' and 'assign io_brinfo_jalr_target = jalr_target;' in alu,'not the actual returned target');lines='\n'.join(l.partition('//')[0].rstrip() for l in core.splitlines());parts=['module pipe(input clock,input [39:0] _alu_exe_unit_io_brinfo_jalr_target,output [39:0] a,output [39:0] b);']
    for n,src in [('b2_jalr_target_REG','_alu_exe_unit_io_brinfo_jalr_target'),('b2_jalr_target','b2_jalr_target_REG')]:
        parts.append(X['only'](r'^  reg +\[39:0\] +'+n+r';$',lines));assign=X['only'](r'^    '+n+r' <= [^;]+;$',lines);need(assign.strip()==n+' <= '+src+';','different target register source');p=lines.index(assign);rows=lines[:p].split('always @(posedge clock) begin')[-1].strip().splitlines();need(rows and all(re.fullmatch(r'\w+ <= [^;]+;',l.strip()) for l in rows),'not an unconditional target register');parts.append('always @(posedge clock) '+assign.strip())
    return '\n'.join([*parts,'assign a=b2_jalr_target_REG;assign b=b2_jalr_target;endmodule',''])

def bench(src):
    ps=re.findall(r'^  (input|output)\s+(?:\[(\d+):0\]\s*)?(\w+)\s*,?\s*(?://.*)?$',src.split('module ALUUnit(',1)[1].split(');',1)[0],re.M);ins=[(n,int(w or 0)+1) for d,w,n in ps if d=='input'];outs=[(n,int(w or 0)+1) for d,w,n in ps if d=='output'];need(len(ps)==len(re.findall(r'^  (?:input|output)\s',src.split('module ALUUnit(',1)[1].split(');',1)[0],re.M)),'incomplete parent interface');cases={'g':'segmented','m':'direct_check','tgt':'compact_target','a':'both','b':'wrong_upper','p':'wrong_parity','k0':'wrong_bit0_carry'};r=['`timescale 1ns/1ps','module tb;integer sg,cy,hc,shape,flip,j,n=0,good=0,bad=0,up=0,down=0,m0=0,m1=0,m2=0,meta=0;reg [63:0] im,su;reg [39:0] canon,previous;reg [38:0] lo;reg [24:0] hi;reg [39:0] diff_seen=0;reg [3:0] transitions=0;reg [39:0] low_sum;reg [31:0] seed=32\'h0fa952b1;function automatic [31:0] word;reg [31:0] x;begin x=seed;x=x^(x<<13);x=x^(x>>17);x=x^(x<<5);seed=x;word=x;end endfunction'];r += [A['decl']('reg',n,w)+';' for n,w in ins]
    for k,c in cases.items():
        r.append(A['inst']('dut_'+c,k,dict((n,n) for n,w in ins)));r.append(f'wire [{sum(w for _,w in outs)-1}:0] all_{k} = {{'+', '.join(k+'.'+n for n,w in outs)+'};');r.append(f'wire [39:0] q1_{k}, q2_{k}; pipe pipe_{k}(clock,{k}.io_brinfo_jalr_target,q1_{k},q2_{k});')
    r+=['task check;reg exp_miss;begin','im={{44{g.imm_xprlen_i30_20[0]}},g.imm_xprlen_i19_12,g.imm_xprlen_i11,g.imm_xprlen_i10_5,g.imm_xprlen_i4_1,g.imm_xprlen_i0};su=io_req_bits_rs1_data+im;low_sum={1\'b0,io_req_bits_rs1_data[38:0]}+{1\'b0,im[38:0]};canon={(su[63:39]=={25{su[39]}})?su[39]:~su[38],su[38:1],1\'b0};exp_miss=!io_get_ftq_pc_next_val||io_get_ftq_pc_next_pc!=canon||!io_get_ftq_pc_entry_cfi_idx_valid||io_get_ftq_pc_entry_cfi_idx_bits!=(io_req_bits_uop_pc_lob[3:1]^{io_get_ftq_pc_entry_start_bank,2\'h0});','if((^canon)===1\'bx||exp_miss===1\'bx ||g.pc_sel!==2 || g.io_brinfo_mispredict!==exp_miss || g.io_brinfo_jalr_target!==canon || (^all_g)===1\'bx && (^({g.io_brinfo_valid,g.io_brinfo_mispredict,g.io_brinfo_jalr_target}))===1\'bx)$fatal(1,"wrong reference JALR %d",n);']
    for k in ('m','tgt','a'):r.append(f'if(all_{k}!==all_g || {k}.io_brinfo_jalr_target!==canon || {k}.io_brinfo_mispredict!==exp_miss) $fatal(1,"wrong full ALU output %0d",n);')
    r+=['if((^b.io_brinfo_mispredict)!==1\'bx && b.io_brinfo_mispredict!=exp_miss)m0=m0+1;if((^p.io_brinfo_mispredict)!==1\'bx && p.io_brinfo_mispredict!=exp_miss)m1=m1+1;if((^k0.io_brinfo_mispredict)!==1\'bx && k0.io_brinfo_mispredict!=exp_miss)m2=m2+1;end endtask',
        'task sample;begin #2;check;clock=1;#2;check;']
    for k in ('g','m','tgt','a'):r.append(f'if(q1_{k}!==canon || (n!=0 && q2_{k}!==previous))$fatal(1,"target did not survive two original stages %0d",n);')
    r+=['previous=canon;clock=0;#2;n=n+1;end endtask','initial begin']+[n+"='0;" for n,w in ins]+['reset=1;repeat(3)begin #1;clock=1;#1;clock=0;end reset=0;',
      'for(sg=0;sg<2;sg=sg+1)for(cy=0;cy<2;cy=cy+1)for(hc=0;hc<6;hc=hc+1)for(shape=0;shape<4;shape=shape+1)for(flip=0;flip<=40;flip=flip+1)begin',
      "case(hc) 0:hi=0;1:hi=1;2:hi=25'h1fffffe;3:hi=25'h1ffffff;4:hi=25'h1000000;default:hi=25'h11775;endcase",
      "if(!sg&&cy)lo={39{1'b1}};else if(sg&&!cy)lo=0;else case(shape) 0:lo=1;1:lo=39'h4000000000;2:lo=39'h3fffffffff;default:lo=39'h4000000001;endcase",
      "io_req_valid=1;io_req_bits_kill=0;io_req_bits_uop_is_jalr=1;io_req_bits_uop_is_br=0;io_req_bits_uop_is_sfb=0;io_req_bits_uop_ctrl_br_type=8;io_req_bits_uop_ctrl_imm_sel=0;io_req_bits_uop_imm_packed=sg?20'hfffff:20'h100;io_req_bits_rs1_data={hi,lo};io_req_bits_uop_br_mask=0;io_req_bits_uop_pc_lob=word();io_get_ftq_pc_entry_start_bank=word();io_get_ftq_pc_next_val=1;io_get_ftq_pc_entry_cfi_idx_valid=1;io_get_ftq_pc_entry_cfi_idx_bits=io_req_bits_uop_pc_lob[3:1]^{io_get_ftq_pc_entry_start_bank,2'h0};",
      "su={hi,lo}+(sg?64'hffffffffffffffff:64'h1);canon={(su[63:39]=={25{su[39]}})?su[39]:~su[38],su[38:1],1'b0};io_get_ftq_pc_next_pc=canon^((flip==40)?40'h0:(40'h1<<flip));sample;",
      "if(im!==(sg?64'hffffffffffffffff:64'h1)||{31'b0,low_sum[39]}!=cy||g.io_brinfo_valid!==1||g.io_brinfo_mispredict!==(flip!=40))$fatal(1,\"coverage/error classification %d\",n);transitions[sg*2+cy]=1;if(flip==40)begin good=good+1;if(hi==25'h1ffffff&&!sg&&cy)up=up+1;if(hi==0&&sg&&!cy)down=down+1;end else begin bad=bad+1;diff_seen[flip]=1;end end",
      'for(j=0;j<256;j=j+1)begin io_req_bits_rs1_data={word(),word()};io_req_bits_uop_imm_packed=word();io_req_bits_uop_ctrl_imm_sel=j%8;io_req_valid=1;io_req_bits_kill=j[3];io_req_bits_uop_br_mask=word();io_brupdate_b1_mispredict_mask=word();io_get_ftq_pc_next_val=(j%4!=0);io_get_ftq_pc_entry_cfi_idx_valid=(j%4!=1);io_get_ftq_pc_entry_cfi_idx_bits=(io_req_bits_uop_pc_lob[3:1]^{io_get_ftq_pc_entry_start_bank,2\'h0})^(j%4==2);#1;im={{44{g.imm_xprlen_i30_20[0]}},g.imm_xprlen_i19_12,g.imm_xprlen_i11,g.imm_xprlen_i10_5,g.imm_xprlen_i4_1,g.imm_xprlen_i0};su=io_req_bits_rs1_data+im;io_get_ftq_pc_next_pc={(su[63:39]=={25{su[39]}})?su[39]:~su[38],su[38:1],1\'b0};sample;if(g.io_brinfo_mispredict!==(j%4!=3))$fatal(1,"metadata priority");meta=meta+1;end',
      "if(n!=4192||good!=96||bad!=3840||!(&diff_seen)||transitions!=4'hf||up==0||down==0||m0==0||m1==0||m2==0||meta!=256)$fatal(1,\"incomplete coverage n=%0d good=%0d bad=%0d wrap=%0d/%0d mutant=%0d/%0d/%0d\",n,good,bad,up,down,m0,m1,m2);",
      '$display("JALR_FULL cycles=%0d good=%0d single_bit_bad=%0d plus_wrap=%0d minus_wrap=%0d meta=%0d wrong_upper=%0d wrong_parity=%0d wrong_lowcarry=%0d",n,good,bad,up,down,meta,m0,m1,m2);$finish;end endmodule',''];return '\n'.join(r)

def run(base,kit,proof,iv,out):
    cfg=json.loads((proof/'result.json').read_bytes());ref=X['doc']('segmented-branch-kit');lock=(kit/'CANDIDATE.sha256').read_bytes();need(h((base/'CANDIDATE.sha256').read_bytes())==ref['base_sha256'] and h(lock)==cfg['segmented_kit_sha256']==ref['candidate_sha256'] and cfg['formals']['general_signed_high_and_predicate']=='proved','different proof/kit');need(not out.exists() and all(out!=p and out not in p.parents and p not in out.parents for p in (base,kit,proof,iv)),'fresh disjoint output');out.mkdir(mode=0o700)
    def leaf(n):
        k='rtl/'+n+'.sv';b=(kit/k).read_bytes();need((h(b)+'  '+k).encode() in lock.splitlines(),'unsealed leaf');return b.decode()
    original=leaf('ALUUnit');need(h(original.encode())==ref['changed']['rtl/ALUUnit.sv'],'wrong parent');fs={'tb.sv':bench(original),'alu.sv':leaf('ALU'),'pipe.sv':target_pipe(leaf('BoomCore'),leaf('ALUExeUnit_2'),original)};parents={n:V['derive'](original,n) for n in V['CASES']}
    for n,s in parents.items():need(h(s.encode())==cfg['derived_alu_sha256'][n],'unproven variant')
    b=parents['both'];parents.update(wrong_upper=one(b,"vcu_jchk_up & (io_req_bits_rs1_data[63:39] == 25'h1FFFFFF)","vcu_jchk_up & (io_req_bits_rs1_data[63:39] == 25'h0)"),wrong_parity=one(b,'~io_get_ftq_pc_next_pc[0] & vcu_jchk_low_ok','vcu_jchk_low_ok'),wrong_bit0_carry=one(b,'io_req_bits_rs1_data[0] & vcu_jadd_imm[0];',"1'b0;"));fs.update({n+'.sv':one(s,'module ALUUnit(','module dut_'+n+'(') for n,s in parents.items()});
    for n,s in fs.items():(out/n).write_bytes(s.encode())
    r=iv/'usr';iver=r/'bin/iverilog';vvp=r/'bin/vvp';lib=r/'lib/x86_64-linux-gnu/ivl';pins=X['doc']('b1-segmented-clocked');need(h(iver.read_bytes())==pins['iverilog_sha256'] and h(vvp.read_bytes())==pins['vvp_sha256'],'different simulator')
    for n,cmd in [('compile',[iver,'-B',lib,'-g2012','-DSYNTHESIS','-s','tb','-o','run.vvp',*fs]),('sim',[vvp,'-M',lib,'run.vvp'])]:
        with (out/(n+'.log')).open('xb') as f:subprocess.run(cmd,cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=160)
    keys=('cycles','good','single_bit_bad','plus_wrap','minus_wrap','meta','wrong_upper','wrong_parity','wrong_lowcarry');m=re.fullmatch(r'JALR_FULL '+' '.join(k+r'=(\d+)' for k in keys)+r'\s*',(out/'sim.log').read_text());need(m,'incomplete clocked test');return dict(scope='Full lane-0 ALU and its real ALU child, actual two target capture equations; directed operands/predictions and controls, not whole-CPU execution or hardware timing.',segmented_kit_sha256=ref['candidate_sha256'],proof_sha256=h((proof/'result.json').read_bytes()),fixture_sha256=h(fs['tb.sv'].encode()),target_capture_sha256=h(fs['pipe.sv'].encode()),coverage=dict(zip(keys,map(int,m.groups()))),iverilog_sha256=pins['iverilog_sha256'],vvp_sha256=pins['vvp_sha256'])

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('base','segmented','proof','iverilog','out'):a.add_argument(n,type=Path)
    p=a.parse_args();r=run(p.base.resolve(strict=True),p.segmented.resolve(strict=True),p.proof.resolve(strict=True),p.iverilog.resolve(strict=True),p.out.resolve());(p.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['coverage']))
