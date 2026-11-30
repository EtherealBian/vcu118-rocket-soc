#!/usr/bin/env python3
"""Restore the real four ALU decision cones and registered B1 kill feedback before comparing the B1-to-LSU variants."""
import argparse
from pathlib import Path
import json
import re
import runpy
import shutil
import subprocess

HERE=Path(__file__).resolve().parent;X=runpy.run_path(str(HERE/'test-mega-b1-to-lsu.py'));B=X['B'];need,one,only,h=(X[k] for k in ('need','one','only','h'));OUT=('io_brinfo_uop_br_tag','io_brinfo_valid','io_brinfo_mispredict')

def tokens(expr):
    return set(re.findall(r'\b[A-Za-z_]\w*',re.sub(r"\b\d+'[bdh][A-Fa-f0-9_]+",'0',expr)))
def sig(src,n,kind):
    found=re.findall(r'^  (?:'+kind+r')\s+(?:\[(\d+):0\]\s+)?'+re.escape(n)+r'\s*(?:[,;=]|(?:\s*//.*)?$)',src,re.M);need(len(found)==1,'unresolved width '+n);return 1+int(found[0]) if found[0] else 1
def decl(d,n,w):return d+' '+(f'[{w-1}:0] ' if w!=1 else '')+n
def conn(b,n):return only(r'^\s*\.'+n+r'\s*\(([^;\n]+)\),?\s*(?://.*)?$',b)
def inst(m,n,p):return m+' '+n+'('+', '.join(f'.{k}({v})' for k,v in p.items())+');'

def alu(src,j,extra=(),returned=False):
    outs=OUT+(('io_brinfo_jalr_target',) if returned and j==0 else ());table={}
    for line in src.splitlines():
        l=line.partition('//')[0].strip();m=re.fullmatch(r'(?:wire\s+(?:\[\d+:0\]\s+)?|assign\s+)(\w+)\s*=\s*([^;]+);',l)
        if m:need(m[1] not in table,'multiple equations');table[m[1]]=(m[2],l)
    used={};body=[];done=set()
    def visit(n):
        if n in done:return
        if n not in table:used[n]=sig(src,n,'input');return
        done.add(n);exp,l=table[n]
        for v in sorted(tokens(exp)):visit(v)
        body.append(l)
    for n in (*outs,*extra):visit(n)
    need({'io_req_bits_rs1_data','io_req_bits_rs2_data','io_req_bits_uop_br_tag','io_brupdate_b1_mispredict_mask','io_req_valid'}<=set(used) and ('io_get_ftq_pc_next_pc' in used)==(j==0),'different branch unit inputs');need(used['io_req_bits_rs1_data']==used['io_req_bits_rs2_data']==64 and used['io_brupdate_b1_mispredict_mask']==20,'wrong mask/operands')
    ports=[decl('input',n,w) for n,w in sorted(used.items())]+[decl('output',n,sig(src,n,'output')) for n in outs]+[decl('output','probe_'+n,sig(src,n,'wire')) for n in extra];body.extend(f'assign probe_{n} = {n};' for n in extra);return 'module alu_core_'+str(j)+'('+', '.join(ports)+');\n'+'\n'.join(body)+'\nendmodule\n',used

def system(kit,core,joined,ins,cache_ports,fault=None,alu_transform=None,returned=False):
    paths={};observed=kit/'CANDIDATE.sha256';seal={k:v for v,k in (l.split('  ',1) for l in observed.read_text().splitlines())};ext={k:w for k,w in ins.items() if k in cache_ports or k in ('clock','_rob_io_flush_valid')};node_inputs={k:k for k in ext};model=[];wires=[];use=[];groups={k:set() for k in ['lane0_rs1','lane0_rs2','remaining_alu_operands','ftq','lane0_immediate','branch_tags','execution_request_valid','cache_other_inputs']};groups['cache_other_inputs']=set(cache_ports)-{X['MASK']}
    def leaf(n):
        raw=(kit/'rtl'/(n+'.sv')).read_bytes();paths[n]=h(raw);need(paths[n]==seal['rtl/'+n+'.sv'],'different execution leaf');return raw.decode()
    for j in range(4):
        typ='ALUExeUnit_'+str(j+2);name='alu_exe_unit'+('_'+str(j) if j else '');child=('ALUUnit','ALUUnit_1','ALUUnit_2','ALUUnit_1')[j];bus=X['node'](core,typ,name);ex=leaf(typ);a_in=X['node'](ex,child,'ALUUnit');original=leaf(child);acut,ports=alu(alu_transform(child,original) if alu_transform else original,j,returned=returned)
        if j==0 and fault=='jalr':acut=one(acut,'~io_get_ftq_pc_next_val |',"1'b0 |")
        model.append(acut);em={};inner={}
        for n in sorted(ports):
            rhs=conn(a_in,n);inner[n]=rhs
            for v in sorted(tokens(rhs)):em[v]=sig(ex,v,'input')
        branchouts=OUT+(('io_brinfo_jalr_target',) if returned and j==0 else ());
        for n in branchouts:need(conn(a_in,n)==n,'execution wrapper rewired branch result');inner[n]=n
        model.append('module alu_wrap_'+str(j)+'('+', '.join([decl('input',n,w) for n,w in sorted(em.items())]+[decl('output',n,sig(ex,n,'output')) for n in branchouts])+');\n'+inst('alu_core_'+str(j),'unit',inner)+'\nendmodule\n');outer={}
        for n in sorted(em):
            rhs=conn(bus,n)
            if n=='io_brupdate_b1_mispredict_mask':
                need(rhs==B['MASKS'][1] and inner[n]==n,'ALU does not use the captured B1 mask');outer[n]='observed[67:48]' if fault=='feedback' else 'observed[47:28]';continue
            outer[n]=rhs
            for v in sorted(tokens(rhs)):
                w=sig(core,v,'input|wire|reg');need(v not in ext or ext[v]==w,'conflicting input '+v);ext[v]=w
            for key,match in [('lane0_rs1',j==0 and n=='io_req_bits_rs1_data'),('lane0_rs2',j==0 and n=='io_req_bits_rs2_data'),('remaining_alu_operands',j>0 and n in ('io_req_bits_rs1_data','io_req_bits_rs2_data')),('ftq',n.startswith('io_get_ftq_pc_')),('lane0_immediate',j==0 and n in ('io_req_bits_uop_ctrl_imm_sel','io_req_bits_uop_imm_packed','io_req_bits_uop_pc_lob')),('branch_tags',n=='io_req_bits_uop_br_tag'),('execution_request_valid',n=='io_req_valid')]:
                if match:groups[key].update(tokens(rhs))
        for o,z in zip(OUT,B['lane'](j)[0]):
            need(conn(bus,o)==z and ins[z]==sig(ex,o,'output'),'execution lane mismatch');wires.append(decl('wire',z,ins[z])+';');outer[o]=z;node_inputs[z]=z
        if returned and j==0:
            n='io_brinfo_jalr_target';wire=conn(bus,n);need(wire=='_alu_exe_unit_io_brinfo_jalr_target' and sig(core,wire,'wire')==sig(ex,n,'output')==40,'changed lane-0 target output');wires.append(decl('wire',wire,40)+';');outer[n]=wire
        use.append(inst('alu_wrap_'+str(j),'lane'+str(j),outer));
    need(set(node_inputs)==set(ins) and all(groups.values()),'unmatched execution/root cut');node_inputs.update(observed='observed',o='o');more=[]
    if returned:
        clean='\n'.join(l.partition('//')[0].rstrip() for l in core.splitlines());q1='b2_jalr_target_REG';q2='b2_jalr_target';src='_alu_exe_unit_io_brinfo_jalr_target'
        for q,dest in [(q1,src),(q2,q1)]:
            wires.append(only(r'^  reg +\[39:0\] +'+q+r';$',clean));assign=only(r'^    '+q+r' <= [^;]+;$',clean);need(assign.strip()==q+' <= '+dest+';','not the real free-running target stage');pos=clean.index(assign);previous=clean[:pos].split('always @(posedge clock) begin')[-1].strip().splitlines();need(previous and all(re.fullmatch(r'\w+ <= [^;]+;',l.strip()) for l in previous),'target capture has a guard or another clock');wires.append('always @(posedge clock) '+assign.strip())
        wires.extend(['assign target_q1 = '+q1+';','assign target_q2 = '+q2+';']);more=['output [39:0] target_q1','output [39:0] target_q2']
    nested=one(joined,'module top(','module sampled_branch_to_mem(');top='module top('+', '.join([decl('input',n,w) for n,w in ext.items()]+['output [67:0] observed','output [2:0] o']+more)+');\n'+'\n'.join(wires+use+[inst('sampled_branch_to_mem','consumer',node_inputs),'endmodule','']);return nested+''.join(model)+top,ext,groups,paths

def run(kit,prior,out,y):
    src,slow,ps=X['proof_inputs'](kit);known=json.loads((prior/'result.json').read_bytes());need(known['physical_base_sha256']==X['doc']('timing-pair')['candidate_sha256'] and known['qualified_consumer_sha256']==h(slow.encode()),'different lower cut');need(not out.exists() and all(out!=p and out not in p.parents and p not in out.parents for p in (kit,prior)), 'fresh disjoint output'); out.mkdir(mode=0o700);need(h(y.read_bytes())==known['yosys_sha256'] and h(Path(shutil.which('berkeley-abc')).read_bytes())==known['abc_sha256'],'wrong mapper')
    def write(n,s):(out/n).write_bytes(s.encode())
    def tool(n,cmd):
        write(n+'.ys',cmd+'\n');f=out/(n+'.log')
        with f.open('xb') as fp:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=fp,stderr=subprocess.STDOUT,check=True,timeout=150)
        return f.read_text()
    digest={};maps={};proof={};mask=X['MASK'];mix=None
    for n in (*X['CASES'],'wrong_feedback','lose_jalr_valid'):
        role=n if n in X['CASES'] else 'stock';parent,regs=X['proposed'](src['BoomCore'],role);p=X['producer'](parent,role,regs);j,ins=X['join'](p,slow,ps);need(h(j.encode())==known['connected_cuts_sha256'][role] and h(parent.encode())==known['derived_core_sha256'][role],'unmatched producer');ver,ext,groups,paths=system(kit,parent,j,ins,ps,{'wrong_feedback':'feedback','lose_jalr_valid':'jalr'}.get(n));write(n+'.v',ver);digest[n]=h(ver.encode());new=(ext,groups,paths);need(mix is None or new==mix,'different observation boundaries');mix=new
    write('miter.v',X['miter'](ext));pos='SAT proof finished - no model found: SUCCESS!';neg='SAT proof finished - model found: FAIL!'
    for n in [*X['CASES'][1:],'wrong_feedback','lose_jalr_valid']:
        start=f'read_verilog -noautowire stock.v; hierarchy -check -top top; proc; flatten; opt; rename top gold; design -stash lhs\nread_verilog -noautowire {n}.v; hierarchy -check -top top; proc; flatten; opt; rename top gate; design -copy-from lhs gold\nread_verilog -noautowire miter.v; hierarchy -check -top check; proc; flatten; opt; check -assert; sat '
        proof[n]={};good=n in X['CASES']
        for label,args in ([('step','-seq 2 -set-at 1 all_same 1 -prove-skip 1'),('flush_then_step','-seq 3 -set-at 1 _rob_io_flush_valid 1 -prove-skip 2')] if good else [('step','-seq 2 -set-at 1 all_same 1 -prove-skip 1')]):
            log=tool('prove-'+n+'-'+label,start+args+' -prove all_same 1 check');need((log.count(pos),log.count(neg))==((1,0) if good else (0,1)),n+' '+label+' unexpected solver decision');proof[n][label]='proved_71_bits' if good else 'counterexample'
    for n in X['CASES']:
        log=tool('map-'+n,f'read_verilog -noautowire {n}.v; hierarchy -check -top top; synth_xilinx -family xcup -flatten -top top; check -assert; write_json {n}.json');need(log.count('Running ABC command: berkeley-abc -s -f')==1,'mapper mismatch');maps[n]=X['measure'](json.loads((out/(n+'.json')).read_bytes())['modules']['top'],ext,groups)
    return dict(scope='Connected execution-side four ALU branch decisions, actual B1 mispredict feedback, sampled B1 state and D-cache/LSU cancellation downstream. Register-read and FTQ inputs free, cache/LSU cut as qualified. Two-state logic only; no routed slack or Fmax.',physical_kit_sha256=known['physical_base_sha256'],downstream_result_sha256=h((prior/'result.json').read_bytes()),execution_sources_sha256=paths,connected_cut_sha256=digest,external_data_bits=sum(ext.values())-1,groups={k:sorted(v) for k,v in groups.items() if k!='cache_other_inputs'},proofs=proof,mapping=maps,yosys_sha256=known['yosys_sha256'],abc_sha256=known['abc_sha256'])

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','prior','fresh','yosys'):a.add_argument(n,type=Path)
    p=a.parse_args();r=run(p.kit.resolve(strict=True),p.prior.resolve(strict=True),p.fresh.resolve(),p.yosys.resolve(strict=True));(p.fresh/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['proofs']))
