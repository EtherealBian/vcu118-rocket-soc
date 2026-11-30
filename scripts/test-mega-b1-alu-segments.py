#!/usr/bin/env python3
"""Segment the real 64-bit branch operand comparison/JALR add before the sampled B1-to-LSU cut."""
import argparse
from pathlib import Path
import json
import re
import runpy
import shutil
import subprocess

HERE=Path(__file__).resolve().parent;A=runpy.run_path(str(HERE/'test-mega-b1-alu-window.py'));X=A['X'];B=X['B'];need,one,only,h=(X[k] for k in ('need','one','only','h'));UNITS=('ALUUnit','ALUUnit_1','ALUUnit_2');LEX='vcu_bcmp_';ADD='vcu_jadd_'

def prefix(els,props,reverse):
    indexes=list(range(len(els)));
    if reverse:indexes=indexes[::-1]
    terms=[]
    for p,i in enumerate(indexes):terms.append('('+' & '.join([*([props[j] for j in indexes[:p]]),els[i]])+')')
    return ' | '.join(terms)

def derive(name,src,with_add):
    a,b='io_req_bits_rs1_data','io_req_bits_rs2_data';old=f'br_ltu = {a} < {b};';decl=only(r'^  wire\s+'+re.escape(old),src);rows=[];lt=[];eq=[]
    for i in range(8):
        rng=f'[{i*8+7}:{i*8}]';l,e=LEX+'lt'+str(i),LEX+'eq'+str(i);rows.extend([f'  wire {l} = {a}{rng} < {b}{rng};',f'  wire {e} = {a}{rng} == {b}{rng};']);lt.append(l);eq.append(e)
    src=one(src,decl,'\n'.join(rows)+'\n'+decl.split(' = ',1)[0]+' = '+prefix(lt,eq,True)+';');pc=only(r'^  wire\s+\[1:0\]\s+pc_sel = [^;]+;',src);src=one(src,pc,one(pc,a+' >= '+b,'~br_ltu'))
    if not with_add or name!='ALUUnit':return src
    line=only(r'^  wire\s+\[63:0\]\s+_jalr_target_xlen_T = [^;]+;',src);imm=only(r'_jalr_target_xlen_T = io_req_bits_rs1_data \+ (\{.*\});',line);rows=[f'  wire [63:0] {ADD}imm = {imm};'];gen=[];prop=[];parts=[]
    for i in range(8):
        r=f'[{i*8+7}:{i*8}]';z=ADD+'sum'+str(i);u=ADD+'prop'+str(i);carry=ADD+'carry'+str(i);y=ADD+'byte'+str(i);left=a+r;right=ADD+'imm'+r;rows += [f"  wire [8:0] {z} = {{1'b0, {left}}} + {{1'b0, {right}}};",f'  wire {u} = &({left} ^ {right});'];value=prefix(gen,prop,True) if i else "1'b0";rows.extend([f'  wire {carry} = {value};',f"  wire [7:0] {y} = {z}[7:0] + {{7'b0, {carry}}};"]);gen.append(z+'[8]');prop.append(u);parts.append(y)
    return one(src,line,'\n'.join(rows)+'\n  wire [63:0] _jalr_target_xlen_T = {'+', '.join(reversed(parts))+'};')

def alu_miter(old,new,idx):
    extra=('br_ltu','pc_sel')+(('_jalr_target_xlen_T','jalr_target') if idx==0 else ());oldcut,ins=A['alu'](old,idx,extra);newcut,other=A['alu'](new,idx,extra);need(ins==other,'changed execution boundary');nm=f'alu_core_{idx}';rows=[one(oldcut,'module '+nm+'(','module gold('),one(newcut,'module '+nm+'(','module gate('),'module check('+', '.join(A['decl']('input',n,w) for n,w in sorted(ins.items()))+', output same, output same_miss);'];pn=list(A['OUT'])+['probe_'+n for n in extra];ws=[A['sig'](old,n,'output') for n in A['OUT']]+[A['sig'](old,n,'wire') for n in extra]
    for mod,s in [('gold','a'),('gate','b')]:
        args={n:n for n in sorted(ins)}
        for n,w in zip(pn,ws):rows.append(A['decl']('wire',s+n,w)+';');args[n]=s+n
        rows.append(A['inst'](mod,'u'+s,args))
    rows+=['assign same = {'+', '.join('a'+n for n in pn)+'} == {'+', '.join('b'+n for n in pn)+'};','assign same_miss = aio_brinfo_mispredict == bio_brinfo_mispredict;endmodule',''];return '\n'.join(rows)

def run(kit,lower,prior,out,y):
    known=json.loads((prior/'result.json').read_bytes());down=json.loads((lower/'result.json').read_bytes());need(known['downstream_result_sha256']==h((lower/'result.json').read_bytes()) and known['physical_kit_sha256']==down['physical_base_sha256'],'wrong sequential baseline');need(not out.exists() and all(out!=p and out not in p.parents and p not in out.parents for p in (kit,lower,prior)),'new disjoint output required');out.mkdir(mode=0o700);src,consumer,ports=X['proof_inputs'](kit);need(h(y.read_bytes())==known['yosys_sha256'] and h(Path(shutil.which('berkeley-abc')).read_bytes())==known['abc_sha256'],'wrong tools')
    def write(n,s):(out/n).write_bytes(s.encode())
    def tool(n,cmd):
        write(n+'.ys',cmd+'\n');f=out/(n+'.log');
        with f.open('xb') as fp:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=fp,stderr=subprocess.STDOUT,check=True,timeout=145)
        return f.read_text()
    leaves={};proof={};maps={};joined={}
    for idx,n in enumerate(UNITS):
        base=(kit/'rtl'/(n+'.sv')).read_bytes().decode();need(h(base.encode())==known['execution_sources_sha256'][n],'wrong ALU source');leaves[n]={}
        for case,with_add in ([('cmp8',False),('arith8',True)] if idx==0 else [('cmp8',False)]):
            new=derive(n,base,with_add);write(f'{case}-{n}.sv',new);leaves[n][case]=h(new.encode());m=alu_miter(base,new,idx);key=case+'-'+n;write(key+'.v',m);log=tool('prove-'+key,f'read_verilog -noautowire {key}.v; hierarchy -check -top check; proc; flatten; opt; check -assert; sat -verify -prove same 1 check');need(log.count('SAT proof finished - no model found: SUCCESS!')==1,'unproven ALU');proof[key]='equivalent'
        if idx==0:
            for bad,fault in [('drop_high_compare',one(derive(n,base,True),"vcu_bcmp_lt7 = io_req_bits_rs1_data[63:56] < io_req_bits_rs2_data[63:56];","vcu_bcmp_lt7 = 1'b0;")),('drop_midcarry',None)]:
                if fault is None:
                    fault=derive(n,base,True);old=only(r'^  wire vcu_jadd_carry4 = [^;]+;',fault);fault=one(fault,old,"  wire vcu_jadd_carry4 = 1'b0;")
                write(bad+'.v',alu_miter(base,fault,idx));log=tool(bad,f'read_verilog -noautowire {bad}.v; hierarchy -check -top check; proc; flatten; opt; check -assert; sat -prove same_miss 1 check');need(log.count('SAT proof finished - model found: FAIL!')==1,'fault reached no branch decision');proof[bad]='branch_mispredict_counterexample'
    for label,role,mode in [('cmp8','stock',False),('arith8','stock',True),('arith8_merged','merged_mis',True),('arith8_paired','paired_mis',True),('arith8_split','split_jalr',True)]:
        parent,regs=X['proposed'](src['BoomCore'],role);j,inp=X['join'](X['producer'](parent,role,regs),consumer,ports);need(h(j.encode())==down['connected_cuts_sha256'][role],'wrong lower branch or consumer');ref,_,_,_=A['system'](kit,parent,j,inp,ports);need(h(ref.encode())==known['connected_cut_sha256'][role],'wrong closed control');f=lambda n,s:derive(n,s,mode);ver,ins,groups,paths=A['system'](kit,parent,j,inp,ports,alu_transform=f);need(paths==known['execution_sources_sha256'],'wrong execution inputs');write(label+'.v',ver);joined[label]=h(ver.encode());log=tool('map-'+label,f'read_verilog -noautowire {label}.v; hierarchy -check -top top; synth_xilinx -family xcup -flatten -top top; check -assert; write_json {label}.json');need(log.count('Running ABC command: berkeley-abc -s -f')==1,'wrong mapper');maps[label]=X['measure'](json.loads((out/(label+'.json')).read_bytes())['modules']['top'],ins,groups)
    return dict(scope='Same-cycle 8-bit-segment branch comparator and optional lane-0 JALR adder; true execution, B1 feedback and MSHR/LSU cut. Two-state ALU proof includes comparison, PC selection and full lane-0 address sum/target. Generic structural depths, not nanoseconds or whole-board timing.',physical_sha256=known['physical_kit_sha256'],closed_baseline_sha256=h((prior/'result.json').read_bytes()),derived_alu_sha256=leaves,proofs=proof,connected_cut_sha256=joined,mapping=maps,yosys_sha256=known['yosys_sha256'],abc_sha256=known['abc_sha256'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','lower','prior','fresh','yosys'):p.add_argument(n,type=Path)
    a=p.parse_args();r=run(a.kit.resolve(strict=True),a.lower.resolve(strict=True),a.prior.resolve(strict=True),a.fresh.resolve(),a.yosys.resolve(strict=True));(a.fresh/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['proofs']))
