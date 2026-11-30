#!/usr/bin/env python3
"""Connect the four real B1 producer lanes to the four-file kit's real MSHR/response/LSU miss equations."""
import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess

HERE=Path(__file__).resolve().parent;B=runpy.run_path(str(HERE/'test-mega-branch-cut.py'));C=runpy.run_path(str(HERE/'test-mega-mshr-connected.py'));M=C['M'];D=C['D'];need=C['need'];MASK='dc_io_lsu_brupdate_b1_mispredict_mask';CASES=('stock','decode','merged_mis','paired_mis','split_jalr')

def doc(n):return json.loads((HERE.parent/'docs'/('perf-mega175-'+n+'.json')).read_bytes())
def h(x):return sha256(x).hexdigest()
def one(s,a,b):need(s.count(a)==1,'ambiguous edit '+a[:65]);return s.replace(a,b)
def only(rx,s):
    ms=re.findall(rx,s,re.M);need(len(ms)==1,'missing/ambiguous '+rx[:80]);return ms[0]
def node(src,t,n):return only(r'^  '+t+' '+n+r' \(([\s\S]*?)^  \);',src)
def port(txt,n):return only(r'^\s*\.'+n+r'\s*\((\w+)\)\s*,?\s*(?://.*)?$',txt)
def proof_inputs(kit):
    kit=kit.resolve(strict=True);ref=doc('timing-pair');lock=(kit/'CANDIDATE.sha256').read_bytes();need(h(lock)==ref['candidate_sha256'],'wrong four-file physical kit');sums={k:v for v,k in (l.split('  ',1) for l in lock.decode().splitlines())};src={}
    for n in ('BoomCore','BoomTile','LSU','BoomNonBlockingDCache',M['P'],M['C'],M['Q']):
        f='rtl/'+n+'.sv';raw=(kit/f).read_bytes();need(sums[f]==h(raw),'changed source: '+n);src[n]=raw.decode()
    need(h(src['BoomCore'].encode())==B['UNIT'],'different B1 parent');srcs={'dc':src['BoomNonBlockingDCache'],'ls':src['LSU'],'tile':src['BoomTile']};D['verify_links'](srcs)
    t=src['BoomTile'];core=node(t,'BoomCore','core');lsu=node(t,'LSU','lsu');dc=node(t,'BoomNonBlockingDCache','dcache');
    for typ,sig in zip(('resolve','mispredict'),B['MASKS']):
        tail='brupdate_b1_'+typ+'_mask';need(only(r'^  assign io_lsu_'+tail+r' = (\w+);',src['BoomCore'])==sig,'wrong core mask output');need(port(core,'io_lsu_'+tail)==port(lsu,'io_core_'+tail)=='_core_io_lsu_'+tail,'wrong core/LSU wire');need(only(r'^  assign io_dmem_'+tail+r' = (\w+);',src['LSU'])=='io_core_'+tail,'LSU inserts a different stage or mask');need(port(lsu,'io_dmem_'+tail)==port(dc,'io_lsu_'+tail)=='_lsu_io_dmem_'+tail,'wrong LSU/cache wire')
    slow,ps=C['connected']('class_local',src[M['P']],src[M['C']],src[M['Q']],srcs);need(h(slow.encode())==ref['backend_connected_cut_sha256']==doc('mshr-connected')['cuts_sha256']['class_local'],'different cache consumer');need(ps[MASK]==20 and [k for k in ps if 'brupdate' in k]==[MASK] and sum(ps.values())==1891,'unexpected external branch cut');return src,slow,ps

def proposed(s,role):
    if role in ('stock','decode'):return B['variant'](s,role),[]
    need(role in ('merged_mis','paired_mis','split_jalr') and 'vcu_b1grp_' not in s,'unsupported proposal');regs=[];edge=[];init=[]
    groups={'merged_mis':[range(4)],'paired_mis':[range(2),range(2,4)],'split_jalr':[range(1,4)]}[role]
    for i,lanes in enumerate(groups):
        q=f'vcu_b1grp_mis_{i}'; regs.append((q,20));dt=[];qt=[]
        for lane in lanes:
            (tag,v,m),(ot,ov,om)=B['lane'](lane)
            term=lambda a,b,c: f"((20'h1 << {a}) & {{20{{{b} & {c}}}}})"
            dt.append(term(tag,v,m));qt.append(term(ot,ov,om))
        after=' & {20{~_rob_io_flush_valid}}' if role!='paired_mis' else '';edge.append(f'    {q} <= ('+' | '.join(dt)+')'+after+';');init.append(f'        {q} = '+' | '.join(qt)+';')
    mask=' | '.join(q for q,w in regs)
    if role=='split_jalr':
        (tag,v,m),(ot,ov,om)=B['lane'](0);q='vcu_b1grp_qual0';regs.append((q,20));edge.append(f"    {q} <= (20'h1 << {tag}) & {{20{{{v} & ~_rob_io_flush_valid}}}};");init.append(f"        {q} = (20'h1 << {ot}) & {{20{{{ov}}}}};");mask='('+mask+') | ('+q+' & {20{'+om+'}})'
    if role=='paired_mis':
        regs.append(('vcu_b1grp_flush',1));edge.append('    vcu_b1grp_flush <= _rob_io_flush_valid;');init.append("        vcu_b1grp_flush = 1'b0;");mask='('+mask+') & {20{~vcu_b1grp_flush}}'
    (dtag,dv,dm),(qtag,qv,qm)=B['lane'](3);decls='\n'.join('  reg '+(f'[{w-1}:0] ' if w>1 else '')+q+';' for q,w in regs)
    s=B['add_after'](s,r'  reg +'+qm+';',decls);s=B['add_after'](s,'    '+qm+' <= '+dm+';','\n'.join(edge));s=B['add_after'](s,'        '+qm+r' = _RANDOM\[','\n'.join(init));rx=r'(^  wire \[19:0\] +'+B['MASKS'][1]+r' = )[^;]+;';s,n=re.subn(rx,lambda m:m[1]+mask+';',s,flags=re.M);need(n==1,'missing mask edit');return s,regs

def producer(src,role,regs):
    m=B['cut'](src,role if role in ('stock','decode') else 'stock','b1_prod')
    if regs:
        clean='\n'.join(l.partition('//')[0].strip() for l in src.splitlines());nb=[];decl=[]
        for q,w in regs:
            z=only(r'^reg +(?:\[\d+:0\]\s+)?'+q+r';$',clean);need(z==('reg '+(f'[{w-1}:0] ' if w>1 else '')+q+';'),'unexpected register width');decl.append(z);nb.append(only(r'^'+q+r' <= [^;]+;$',clean))
        anchor=B['lane'](3)[1][-1]+' <= '+B['lane'](3)[0][-1]+';';need((anchor+'\n'+'\n'.join(nb)) in clean,'proposal not unconditionally sampled at verified original clock edge');m=one(m,'\nalways @(posedge clock) begin\n','\n'+'\n'.join(decl)+'\nalways @(posedge clock) begin\n'+'\n'.join(nb)+'\n')
    return m

def join(prod,slow,ps,wrong=None):
    ins={'clock':1,'_rob_io_flush_valid':1};pin=lambda w: f'[{w-1}:0] ' if w>1 else ''
    for i in range(4):
        for n,w in zip(B['lane'](i)[0],(5,1,1)):ins[n]=w
    pnames=list(ins);ins.update({k:v for k,v in ps.items() if k!=MASK});need(len(ins)==len(ps)+13 and sum(ins.values())==1901,'unexpected cut')
    # The extraction packs resolve, mispredict, and all four raw B2 records.
    need('assign observed = {'+', '.join([*B['MASKS'],*(k for i in range(4) for k in B['lane'](i)[1])])+'};' in prod,'unexpected producer packing')
    mask='observed[47:28]' if wrong is None else wrong
    args=[f'.{n}('+ (mask if n==MASK else n)+')' for n in sorted(ps)];w='module top('+', '.join('input '+pin(w)+n for n,w in ins.items())+', output [67:0] observed, output [2:0] o);\n';w+='b1_prod branch('+', '.join('.'+n+'('+n+')' for n in pnames)+', .observed(observed));\n';w+='dc_connected memory('+', '.join(args)+', .o(o));\nendmodule\n';return prod+one(slow,'module top(','module dc_connected(')+w,ins

def miter(ins,flip=None):
    ports=', '.join('input '+(f'[{w-1}:0] ' if w>1 else '')+n for n,w in ins.items());rows=['module check('+ports+', output all_same, output miss_same, output lane0_same, output lane1_same);','wire [67:0] a,b;wire [2:0] da,db;']
    for mod,o,d in [('gold','a','da'),('gate','b','db')]:
        args=[f'.{n}('+('~'+n if mod=='gate' and n==flip else n)+')' for n in ins];rows.append(f'{mod} u_{o}('+', '.join(args)+f', .observed({o}), .o({d}));')
    rows+=['assign all_same=(a==b) & (da==db);assign miss_same=da[2]==db[2];assign lane0_same=da[0]==db[0];assign lane1_same=da[1]==db[1];endmodule',''];return '\n'.join(rows)

def measure(mod,ins,launch_inputs=None):
    pins=mod['ports'];need(set(pins)==set(ins)|{'observed','o'} and all(len(pins[k]['bits'])==v for k,v in ins.items()),'map interface drift');inputs={b for n in ins for b in pins[n]['bits']};need(len(inputs)==sum(ins.values()) and all(isinstance(b,int) for b in inputs),'aliased primary inputs');ff=set();ends=[];deps={};cells=Counter()
    for c in mod['cells'].values():
        kind=c['type'];cells[kind]+=1;links=c['connections'];io=c['port_directions'];
        if kind.startswith('FD'):
            need(kind=='FDRE' and links['C']==pins['clock']['bits'] and links['CE']==['1'] and links['R']==['0'],'unexpected clock or enables');ff.update(links['Q']);ends.extend(links['D']);continue
        need(re.fullmatch(r'LUT[1-6]|MUXF[789]|INV|MUXCY|XORCY',kind),'unexpected primitive '+kind);out=[b for p,bs in links.items() if io[p]=='output' for b in bs];need(len(out)==1 and out[0] not in deps,'multiple drivers');deps[out[0]]=[b for p,bs in links.items() if io[p]=='input' for b in bs]
    obs=pins['observed']['bits'];raw=set(obs[:28]);need(len(obs)==68 and len(raw)==28 and raw<=ff,'B2 binary flop outputs no longer available');dc=pins['o']['bits'];need(len(dc)==3,'bad consumer count');groups={'all_sampled_q':ff,'new_q':ff-raw,'raw_binary_q':raw,'raw_valid_q':{obs[i*7+1] for i in range(4)},'raw_miss_q':{obs[i*7] for i in range(4)},'raw_tag_q':{b for i in range(4) for b in obs[i*7+2:i*7+7]},'flush_d':set(pins['_rob_io_flush_valid']['bits'])}
    if launch_inputs is None:
        for j,k in enumerate(('tag_d','valid_d','miss_d')):groups[k]={v for i in range(4) for v in pins[B['lane'](i)[0][j]]['bits']}
        groups['cache_other_inputs']={v for n in ins if not (n in ['clock','_rob_io_flush_valid'] or n.startswith('_alu_exe_unit')) for v in pins[n]['bits']}
    else:
        for name,signals in launch_inputs.items():need(len(signals)>0,'empty launch group '+name);groups[name]={v for n in signals for v in pins[n]['bits']}
    targets={'any_flop_input':ends,'resolve_mask':obs[48:],'miss_mask':obs[28:48],'cache_response_0':[dc[0]],'cache_response_1':[dc[1]],'lsu_miss':[dc[2]]};meas={}
    for k,roots in groups.items():
        @lru_cache(None)
        def depth(b):
            if b in roots:return 0
            if b in ff or b in inputs or b in ('0','1'):return -10000
            need(b in deps,'unknown or floating mapped signal');return 1+max(depth(v) for v in deps[b])
        meas[k]={}
        for n,bs in targets.items():
            v=max(map(depth,bs));meas[k][n]=v if v>=0 else None
    return dict(cells=dict(sorted(cells.items())),structural_primitive_depth=meas)

def run(kit,out,y):
    need(not out.exists() and kit!=out and kit not in out.parents and out not in kit.parents,'fresh disjoint output required');src,slow,ps=proof_inputs(kit);out.mkdir(mode=0o700);ys=doc('deferred-busy');abc=Path(shutil.which('berkeley-abc')).resolve(strict=True);need(h(y.read_bytes())==ys['yosys_sha256'] and h(abc.read_bytes())==ys['abc_sha256'],'different mapper');cases={};ids={};cuts={};maps={};proofs={}
    def write(f,text):(out/f).write_bytes(text.encode())
    def tool(n,cmd):
        write(n+'.ys',cmd+'\n');p=out/(n+'.log')
        with p.open('xb') as f:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,check=True,stdout=f,stderr=subprocess.STDOUT,timeout=195)
        return p.read_text()
    for n in CASES:
        parent,regs=proposed(src['BoomCore'],n);prod=producer(parent,n,regs);joined,ins=join(prod,slow,ps);write(n+'-BoomCore.sv',parent);write(n+'.v',joined);cases[n]=(parent,regs,prod,joined);ids[n]=h(parent.encode());cuts[n]=h(joined.encode())
    need(ids['decode']==doc('branch-mask')['mapping']['decode']['core_sha256'],'previously qualified decode bytes differ')
    for n,pc in [('wrong_mask','observed[67:48]'),('rotated_mask','{observed[46:28],observed[47]}')]:
        j,_=join(cases['stock'][2],slow,ps,pc);write(n+'.v',j)
    n='drop_flush';parent,regs,_,_=cases['merged_mis'];mark=only(r'^    vcu_b1grp_mis_0 <= [^;]+;',parent);fault=one(parent,mark,one(mark,' & {20{~_rob_io_flush_valid}}',''));j,_=join(producer(fault,'merged_mis',regs),slow,ps);write(n+'.v',j)
    parent,regs,_,_=cases['paired_mis'];badmask=one(parent,' & {20{~vcu_b1grp_flush}};', ' & {20{~_rob_io_flush_valid}};');j,_=join(producer(badmask,'paired_mis',regs),slow,ps);write('next_flush.v',j);write('miter.v',miter(ins));
    for n in [*CASES[1:],'wrong_mask','rotated_mask','drop_flush','next_flush']:
        prop='all_same' if n in CASES else 'miss_same';cmd=f'read_verilog -noautowire stock.v; hierarchy -check -top top; proc; flatten; opt; rename top gold; design -stash lhs\nread_verilog -noautowire {n}.v; hierarchy -check -top top; proc; flatten; opt; rename top gate; design -copy-from lhs gold\nread_verilog -noautowire miter.v; hierarchy -check -top check; proc; flatten; opt; check -assert; sat -seq 2 -prove-skip 1 -prove {prop} 1 check';log=tool('prove-'+n,cmd);pos='SAT proof finished - no model found: SUCCESS!';neg='SAT proof finished - model found: FAIL!';need((log.count(pos),log.count(neg))==((1,0) if n in CASES else (0,1)),'unexpected SAT '+n);proofs[n]='equivalent_71_bits_after_edge' if n in CASES else 'LSU_miss_counterexample'
    for i in range(4):
        n=f'miss_lane_{i}';write(n+'-miter.v',miter(ins,B['lane'](i)[0][2]));log=tool(n,f'read_verilog -noautowire stock.v; hierarchy -check -top top; proc; flatten; opt; rename top gold; copy gold gate; read_verilog -noautowire {n}-miter.v; hierarchy -check -top check; proc; flatten; opt; check -assert; sat -seq 2 -set-at 2 miss_same 0 -show miss_same check');need(log.count('SAT solving finished - model found:')==1,'missing LSU sensitivity for lane '+str(i));proofs[n]='LSU_miss_sensitive'
    for n in CASES:
        log=tool('map-'+n,f'read_verilog -noautowire {n}.v; hierarchy -check -top top; synth_xilinx -family xcup -flatten -top top; check -assert; write_json {n}.json');need(log.count('Running ABC command: berkeley-abc -s -f')==1,'mapper mismatch');maps[n]=measure(json.loads((out/(n+'.json')).read_bytes())['modules']['top'],ins)
    return dict(scope='B1 sequential production cut connected to the already verified four-file combinational MSHR, D-cache response and LSU miss cut. Two-state after one common edge; combinational primitive depth only. Other cache/LSU state is free; not post-place timing, full-state reachability or CoreMark.',physical_base_sha256=doc('timing-pair')['candidate_sha256'],qualified_consumer_sha256=h(slow.encode()),protected_binary_readout_bits=28,mask_bits=40,consumer_output_bits=3,external_data_bits=sum(ins.values())-1,parents_sha256={k:h(v.encode()) for k,v in src.items()},derived_core_sha256=ids,connected_cuts_sha256=cuts,proofs=proofs,mapping=maps,yosys_sha256=ys['yosys_sha256'],abc_sha256=ys['abc_sha256'])

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for name in ('kit','fresh','yosys'):a.add_argument(name,type=Path)
    v=a.parse_args();r=run(v.kit.resolve(strict=True),v.fresh.resolve(),v.yosys.resolve(strict=True));(v.fresh/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['proofs']))
