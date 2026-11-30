#!/usr/bin/env python3
"""Clock full original/segmented execution ALUs, including cross-byte JALR carries and FTQ comparisons."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;S=runpy.run_path(str(HERE/'test-mega-b1-alu-segments.py'));A=S['A'];X=S['X'];need,one,h=X['need'],X['one'],X['h']

def bench(src,unit,main):
    head=X['only'](r'^module '+unit+r'\(([\s\S]*?)^\);',src);ports=re.findall(r'^  (input|output)\s+(?:\[(\d+):0\]\s*)?(\w+)\s*,?\s*(?://.*)?$',head,re.M);need(len(ports)==len(re.findall(r'^  (?:input|output)\s',head,re.M)),'unknown ALU port');ins=[(n,1+int(w) if w else 1) for d,w,n in ports if d=='input'];outs=[(n,1+int(w) if w else 1) for d,w,n in ports if d=='output'];kinds=['g','a']+(['b'] if main else []);r=['`timescale 1ns/1ps','module tb;','integer t,k,checks=0,hit=0,miss=0,bad=0;reg [31:0] rng=32\'h8cae1379;function automatic [31:0] word; reg [31:0] x;begin x=rng;x=x^(x<<13);x=x^(x>>17);x=x^(x<<5);rng=x;word=x;end endfunction','reg [63:0] single_bits=0,im,expect_sum;reg [64:0] mask,partial;reg [39:0] canon;reg [6:0] got_carry=0,got_no_carry=0;reg [15:0] br_types=0;reg [1:0] wantpc;'];r += [A['decl']('reg',n,w)+';' for n,w in ins]
    for s in kinds:
        r.append(A['inst']('u_'+s,s,dict((n,n) for n,w in ins)));r.append(f'wire [{sum(w for _,w in outs)-1}:0] all_{s} = {{'+', '.join(s+'.'+n for n,w in outs)+'};')
    r+=['task check;begin','case(io_req_bits_uop_ctrl_br_type)','8:wantpc=2;7:wantpc=1;6:wantpc=io_req_bits_rs1_data<io_req_bits_rs2_data;5:wantpc=$signed(io_req_bits_rs1_data)<$signed(io_req_bits_rs2_data);4:wantpc=io_req_bits_rs1_data>=io_req_bits_rs2_data;3:wantpc=$signed(io_req_bits_rs1_data)>=$signed(io_req_bits_rs2_data);2:wantpc=io_req_bits_rs1_data==io_req_bits_rs2_data;1:wantpc=io_req_bits_rs1_data!=io_req_bits_rs2_data;default:wantpc=0;endcase', 'if(all_g!==all_a || g.pc_sel!==wantpc || a.pc_sel!==wantpc || (^({g.io_brinfo_uop_br_tag,g.io_brinfo_valid,g.io_brinfo_mispredict}))===1\'bx) $fatal(1,"branch or public port mismatch %d",t);', 'br_types[io_req_bits_uop_ctrl_br_type]=1;']
    if main:r+=['im={{44{g.imm_xprlen_i30_20[0]}},g.imm_xprlen_i19_12,g.imm_xprlen_i11,g.imm_xprlen_i10_5,g.imm_xprlen_i4_1,g.imm_xprlen_i0};expect_sum=io_req_bits_rs1_data+im;canon={(expect_sum[63:39]=={25{expect_sum[39]}})?expect_sum[39]:~expect_sum[38],expect_sum[38:1],1\'b0};', 'if(g._jalr_target_xlen_T!==expect_sum||a._jalr_target_xlen_T!==expect_sum||g.jalr_target!==canon||a.jalr_target!==canon)$fatal(1,"sum or canonical JALR mismatch %d",t);', 'for(k=1;k<=7;k=k+1)begin mask=(65\'h1<<(8*k))-1;partial=({1\'b0,io_req_bits_rs1_data}&mask)+({1\'b0,im}&mask);if(partial[8*k])got_carry[k-1]=1;else got_no_carry[k-1]=1;end', 'if(t>=512&&t<1024)begin if(im!==1 || g.io_brinfo_valid!==1 || g.io_brinfo_mispredict!==(t[0]))$fatal(1,"wrong directed JALR epoch %d",t);if(t[0])miss=miss+1;else hit=hit+1;end', 'if((^b.io_brinfo_mispredict)!==1\'bx && b.io_brinfo_mispredict!=g.io_brinfo_mispredict)bad=bad+1;']
    r+=['checks=checks+1;end endtask','initial begin']+[n+"='0;" for n,w in ins]+['reset=1;repeat(3)begin #1;clock=1;#1;clock=0;end reset=0;','for(t=0;t<2048;t=t+1)begin']
    for n,w in ins:
        if n in ('clock','reset'):continue
        r.append(n+'={'+', '.join('word()' for _ in range((w+31)//32))+'};')
    r+=['io_req_bits_uop_ctrl_br_type=t%16;if(t<512) begin k=(t/2)%64; if(t[0])begin io_req_bits_rs1_data=64\'h1<<k;io_req_bits_rs2_data=0;end else begin io_req_bits_rs1_data=0;io_req_bits_rs2_data=64\'h1<<k;end single_bits[k]=1;end', 'if(t>=1024&&t%11==0)io_req_bits_rs2_data=io_req_bits_rs1_data;']
    if main:r+=['if(t>=512&&t<1024)begin k=(t/2)%8+1;io_req_bits_rs1_data=(64\'h1<<(8*k))-1;io_req_bits_uop_ctrl_imm_sel=0;io_req_bits_uop_imm_packed=20\'h100;io_req_bits_uop_ctrl_br_type=8;io_req_valid=1;io_req_bits_kill=0;io_req_bits_uop_br_mask=0;io_req_bits_uop_is_jalr=1;io_req_bits_uop_is_br=0;io_get_ftq_pc_next_val=1;io_get_ftq_pc_entry_cfi_idx_valid=1;io_get_ftq_pc_entry_cfi_idx_bits=(io_req_bits_uop_pc_lob[3:1]^{io_get_ftq_pc_entry_start_bank,2\'h0});expect_sum=io_req_bits_rs1_data+64\'h1;canon={(expect_sum[63:39]=={25{expect_sum[39]}})?expect_sum[39]:~expect_sum[38],expect_sum[38:1],1\'b0};io_get_ftq_pc_next_pc=canon^(t[0]?40\'h2:40\'h0);end']
    r+=['#2;check;clock=1;#2;check;clock=0;#2;end','if(checks!=4096||!(&single_bits)||!(&br_types))$fatal(1,"missing comparison coverage");']
    if main:r+=['if(hit!=512||miss!=512||!(&got_carry)||!(&got_no_carry)||bad<8)$fatal(1,"missing JALR coverage %0d %0d %h %h %0d",hit,miss,got_carry,got_no_carry,bad);'];
    r+=['$display("ALU_MATCH cycles=2048 samples=%0d branch_types=%h single_bits=%h hit=%0d miss=%0d carry=%h no_carry=%h wrong_sum_decisions=%0d",checks,br_types,single_bits,hit,miss,got_carry,got_no_carry,bad);$finish;end endmodule',''];return '\n'.join(r)

def run(kit,proof,tools,out):
    rec=json.loads((proof/'result.json').read_bytes());pins=X['doc']('freelist-clocked');iv=tools/'usr/bin/iverilog';vp=tools/'usr/bin/vvp';lib=tools/'usr/lib/x86_64-linux-gnu/ivl';need(h(iv.read_bytes())==pins['iverilog_sha256'] and h(vp.read_bytes())==pins['vvp_sha256'],'unexpected simulator');seal=(kit/'CANDIDATE.sha256').read_bytes();need(h(seal)==rec['physical_sha256'] and not out.exists() and all(out!=p and out not in p.parents and p not in out.parents for p in (kit,proof,tools)),'different kit or not a disjoint new directory');out.mkdir(mode=0o700);rows={}
    def raw(n):
        d=(kit/'rtl'/(n+'.sv')).read_bytes();need((h(d)+'  rtl/'+n+'.sv').encode() in seal.splitlines(),'unsealed source');return d.decode()
    for idx,unit in enumerate(S['UNITS']):
        main=idx==0;source=raw(unit);new=S['derive'](unit,source,True);need(h(new.encode())==rec['derived_alu_sha256'][unit]['arith8' if main else 'cmp8'],'different candidate');w=out/unit;w.mkdir();stim=bench(source,unit,main);files={'tb.sv':stim,'alu.sv':raw('ALU'),'g.sv':one(source,'module '+unit+'(','module u_g('),'a.sv':one(new,'module '+unit+'(','module u_a(')}
        if main:files['b.sv']=one(one(new,X['only'](r'^  wire vcu_jadd_carry4 = [^;]+;',new),"  wire vcu_jadd_carry4 = 1'b0;"),'module '+unit+'(','module u_b(')
        for n,s in files.items():(w/n).write_bytes(s.encode())
        for cmd,argv in [('compile',[iv,'-B',lib,'-g2012','-DSYNTHESIS','-s','tb','-o','run.vvp',*files]),('sim',[vp,'-M',lib,'run.vvp'])]:
            with (w/(cmd+'.log')).open('xb') as f:subprocess.run(argv,cwd=w,stdout=f,stderr=subprocess.STDOUT,timeout=150,check=True)
        text=(w/'sim.log').read_text();ms=re.findall(r'^ALU_MATCH cycles=2048 samples=4096 branch_types=ffff single_bits=ffffffffffffffff hit=(\d+) miss=(\d+) carry=([0-9a-f]+) no_carry=([0-9a-f]+) wrong_sum_decisions=(\d+)$',text,re.M);need(len(ms)==1,'missing final summary');hit,miss,carry,no,bad=ms[0];rows[unit]=dict(comparisons=4096,branch_encodings=16,isolated_difference_bits=64,directed_jalr_hits=int(hit),directed_jalr_misses=int(miss),carry_boundary_mask=int(carry,16),no_carry_boundary_mask=int(no,16),wrong_carry_decision_differences=int(bad),fixture_sha256=h(stim.encode()))
    return dict(scope='Complete actual ALUUnit types, real ALU child, full public outputs compared under common explicit stimulus before/after clocks. Synthetic inputs and digital simulation; not a CPU execution or physical timing.',physical_sha256=rec['physical_sha256'],proof_sha256=h((proof/'result.json').read_bytes()),cases=rows,iverilog_sha256=pins['iverilog_sha256'],vvp_sha256=pins['vvp_sha256'])

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','proof','iverilog','out'):a.add_argument(n,type=Path)
    v=a.parse_args();r=run(v.kit.resolve(strict=True),v.proof.resolve(strict=True),v.iverilog.resolve(strict=True),v.out.resolve());(v.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['cases']))
