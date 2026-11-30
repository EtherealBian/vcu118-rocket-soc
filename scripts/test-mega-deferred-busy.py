#!/usr/bin/env python3
"""Retiming experiment on the actual integer rename scoreboard, not a running kit."""
import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess

HERE=Path(__file__).resolve().parent
TOP='RenameBusyTable'; FAST=(2,4,6,8)
def need(x,msg):
    if not x:raise ValueError(msg)
def one(s,a,b):
    need(s.count(a)==1,'ambiguous substitution: '+a[:40]);return s.replace(a,b)
def h(data):return sha256(data).hexdigest()
def mask(a,v):return f"128'h1 << {a} & {{128{{{v}}}}}"
def wb(i):return mask(f'io_wb_pdsts_{i}',f'io_wb_valids_{i}')
def alloc(i):return mask(f'io_ren_uops_{i}_pdst',f'io_rebusy_reqs_{i}')

def derive(src):
    old='busy_table & ~('+' | '.join(wb(i) for i in range(10))+') | '+' | '.join(alloc(i) for i in range(4))
    need('busy_table <= '+old+';' in src,'reference next-state changed')
    fixed='vcu_base & ~('+' | '.join(mask(f'vcu_faddr_{i}',f'vcu_fvalid_{i}') for i in FAST)+')'
    setmask=' | '.join(mask(f'vcu_saddr_{i}',f'vcu_svalid_{i}') for i in range(4))
    regs=['  reg [127:0] vcu_base;']; transfers=[]; init=[]
    for prefix,nums in [('f',FAST),('s',range(4))]:
        for i in nums:
            addr=f'vcu_{prefix}addr_{i}';valid=f'vcu_{prefix}valid_{i}'
            va=f'io_wb_valids_{i}' if prefix=='f' else f'~reset & io_rebusy_reqs_{i}'
            a=f'io_wb_pdsts_{i}' if prefix=='f' else f'io_ren_uops_{i}_pdst'
            regs += [f'  reg [6:0] {addr};',f'  reg {valid};'];transfers += [f'    {addr} <= {a};',f'    {valid} <= {va};'];init.append(f"        {valid} = 1'b0;")
    regs.append('  wire [127:0] busy_table = ('+fixed+') | '+setmask+';')
    src=one(src,'  reg  [127:0] busy_table;','\n'.join(regs)); src=one(src,'  always @(posedge clock) begin','  always @(posedge clock) begin\n'+'\n'.join(transfers))
    src=one(src,"busy_table <= 128'h0;","vcu_base <= 128'h0;");src=one(src,'busy_table <= '+old+';', 'vcu_base <= busy_table & ~('+' | '.join(wb(i) for i in range(10) if i not in FAST)+');')
    src=one(src,'        busy_table = {','\n'.join(init)+'\n        vcu_base = {');return src

def direct_reads(src):
    # The original shift exposes only its LSB at the parent interface. Select
    # the base addressed bit in parallel with tag equality rather than indexing
    # the entire post-merge vector. Do not change the state feedback equation.
    for j in range(4):
        for op in (1,2):
            addr=f'io_ren_uops_{j}_prs{op}';net=f'_io_busy_resps_{j}_prs{op}_busy_T'
            need(f'assign io_busy_resps_{j}_prs{op}_busy = {net}[0];' in src,'different read port boundary')
            def hits(prefix,indices):return ' | '.join(f'(vcu_{prefix}valid_{i} & (vcu_{prefix}addr_{i} == {addr}))' for i in indices)
            word=f'(vcu_base[{addr}] & ~({hits("f",FAST)})) | ({hits("s",range(4))})'
            src=one(src,f'{net} = busy_table >> {addr};',f"{net} = {{127'h0, {word}}};")
    return src

def interfaces(parent,core):
    def instance(s,m,i):return re.findall(r'^  '+m+' '+i+r' \((.*?)^  \);',s,re.M|re.S)[0]
    def pin(ins,n):
        m=re.findall(r'\.'+n+r'\s*\(([^()]+)\)',ins);need(len(m)==1,'bad pin: '+n);return m[0]
    ren=instance(core,'RenameStage','rename_stage'); busy=instance(parent,TOP,'busytable')
    for j,i in enumerate(FAST):
        sfx='_'+str(j) if j else '';need(pin(ren,f'io_wakeups_{i}_valid')=='fast_wakeup'+sfx+'_valid','wrong fast wake source');need(pin(busy,f'io_wb_valids_{i}')==f'io_wakeups_{i}_valid' and pin(busy,f'io_wb_pdsts_{i}')==f'io_wakeups_{i}_bits_uop_pdst','wrong integer table input')

def instrument(src,n):
    src=one(src,'module '+TOP+'(',f'module {n}(\n  output [127:0] probe,');return one(src,'endmodule','  assign probe = busy_table;\nendmodule')

def harness(src):
    hdr=src.split('module '+TOP+'(',1)[1].split(');',1)[0];fields=re.findall(r'^\s*(input|output)\s+(\[6:0\]\s+)?(\w+)\s*,?',hdr,re.M)
    inp=[(n, w.strip()) for k,w,n in fields if k=='input'];output=[n for k,w,n in fields if k=='output'];need(len(output)==8 and len(inp)==38 and sum(w!='' for n,w in inp)==22,'wrong busy-table interface')
    pins=', '.join(f'input {w} {n}' for n,w in inp);rows=['module miter('+pins+', output same, output zeroed, output read_same, output both_read0);','wire [127:0] g,a; wire [7:0] gr, ar;']
    for mod,v in [('gold','g'),('alt','a')]:
        args=[f'.{n}({n})' for n,w in inp]+[f'.{n}({v}r[{i}])' for i,n in enumerate(output)]+[f'.probe({v})'];rows.append(f'{mod} {v}0('+', '.join(args)+');')
    return '\n'.join([*rows,'assign both_read0 = gr[0] & ar[0]; assign same = g == a; assign read_same = gr == ar; assign zeroed = (g == 0) && (a == 0); endmodule',''])

def metrics(mod):
    cells=mod['cells'];pins=mod['ports'];comb={}; q=set();ends=[];counts=Counter()
    for c in cells.values():
        t=c['type'];p=c['connections'];counts[t]+=1
        if t.startswith('FD'):
            q.update(p['Q']);ends.extend(b for n,bits in p.items() if n not in ('Q','C') for b in bits if isinstance(b,int));continue
        need(re.fullmatch(r'LUT[1-6]|MUXF[789]|INV',t),'unexpected mapped primitive '+t)
        outs=[b for n,z in p.items() if c['port_directions'][n]=='output' for b in z]; ins=[b for n,z in p.items() if c['port_directions'][n]=='input' for b in z];need(len(outs)==1 and outs[0] not in comb,'non-unique driver');comb[outs[0]]=ins
    inputs={b for p in pins.values() if p['direction']=='input' for b in p['bits']};reads=[b for p in pins.values() if p['direction']=='output' for b in p['bits']];out={}
    for label,start in [('fast_valid',{pins[f'io_wb_valids_{i}']['bits'][0] for i in FAST}),('fast_pdst',{b for i in FAST for b in pins[f'io_wb_pdsts_{i}']['bits']}),('register_q',q),('all_inputs_except_clock',inputs-set(pins['clock']['bits']))]:
        @lru_cache(None)
        def depth(b):
            if b in start:return 0
            if b in inputs or b in q or b in ('0','1'):return -10000
            need(b in comb,'missing producer');return 1+max(depth(v) for v in comb[b])
        ds=[max(map(depth,target)) for target in (ends,reads)];out[label]=[n if n>=0 else None for n in ds]
    return dict(primitive_counts=dict(sorted(counts.items())),max_levels_to_ff_input_and_read_port=out)

def run(kit,out,y):
    seal=json.loads((HERE.parent/'docs/perf-mega175-timing-pair.json').read_bytes())['candidate_sha256'];raw=(kit/'CANDIDATE.sha256').read_bytes();need(h(raw)==seal,'wrong candidate base');members=dict((line.split('  ')[1],line.split('  ')[0]) for line in raw.decode().splitlines());srcs={}
    for n in (TOP,'RenameStage','BoomCore'):
        p='rtl/'+n+'.sv';b=(kit/p).read_bytes();need(h(b)==members[p],'changed RTL');srcs[n]=b.decode()
    need(not out.exists() and kit!=out and kit not in out.parents and out not in kit.parents,'new disjoint workspace required');out.mkdir(mode=0o700)
    src=srcs[TOP];interfaces(srcs['RenameStage'],srcs['BoomCore']);base=derive(src);abc=Path(shutil.which('berkeley-abc')).resolve(strict=True);tools=json.loads((HERE.parent/'docs/perf-mega175-fetch-row-select.json').read_bytes());need(h(y.read_bytes())==tools['yosys_sha256'] and h(abc.read_bytes())==tools['abc_sha256'],'different toolchain')
    def write(n,s):(out/n).write_bytes(s.encode())
    def invoke(n,cmd):
        write(n+'.ys',cmd+'\n');f=out/(n+'.log')
        with f.open('xb') as fp:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=fp,stderr=subprocess.STDOUT,check=True,timeout=240)
        return f.read_text()
    maps={};proof={};write('miter.v',harness(src));write('gold.v',instrument(src,'gold'))
    for case,text in [('stock',src),('deferred',base),('direct_reads',direct_reads(base))]:
        write(case+'.sv',text);log=invoke('map-'+case,f'read_verilog -sv -DSYNTHESIS -noautowire {case}.sv\nsynth_xilinx -family xcup -top {TOP} -flatten\ncheck -assert; write_json map-{case}.json');need('Running ABC command' in log,'missing technology mapping');maps[case]=metrics(json.loads((out/('map-'+case+'.json')).read_bytes())['modules'][TOP])
    badtag=one(base,'vcu_faddr_8 <= io_wb_pdsts_8;', 'vcu_faddr_8 <= io_wb_pdsts_6;')
    badreset=one(base,'vcu_svalid_3 <= ~reset & io_rebusy_reqs_3;', 'vcu_svalid_3 <= io_rebusy_reqs_3;')
    expr=re.findall(r'wire \[127:0\] busy_table = \((vcu_base & ~\(.+?\))\) \| (.+?);',base);need(len(expr)==1,'wrong logical encoding');a,b=expr[0];badprio=one(base,'('+a+') | '+b+';', '('+b+' | vcu_base) & '+a.split(' & ',1)[1]+';')
    direct=direct_reads(base); key='vcu_base[io_ren_uops_3_prs2]';badread=one(direct,key,'vcu_base[io_ren_uops_2_prs2]')
    for name,design,checks in [('deferred',base,['reset','step']),('direct_reads',direct,['reset','step']),('wrong_read',badread,['step']),('wrong_lane',badtag,['step']),('clear_beats_alloc',badprio,['step']),('rebusing_on_reset',badreset,['reset'])]:
        write(name+'-probe.v',instrument(design,'alt'));proof[name]={}
        if name in ('deferred','direct_reads'):
            collision=invoke(name+'-collision',f'read_verilog -sv -DSYNTHESIS -noautowire gold.v {name}-probe.v miter.v\nhierarchy -check -top miter; proc; flatten; opt; check -assert; sat -seq 2 -set-at 1 same 1 -set-at 1 reset 0 -set-at 1 io_rebusy_reqs_3 1 -set-at 1 io_wb_valids_8 1 -set-at 1 io_ren_uops_3_pdst 127 -set-at 1 io_wb_pdsts_8 127 -set-at 2 io_ren_uops_0_prs1 127 -set-at 2 both_read0 1 -show both_read0 miter')
            need(collision.count('SAT solving finished - model found:')==1,'no witness for a simultaneous allocate/wakeup');proof[name]['collision_nonvacuous']=True
        for check in checks:
            extra='-set-at 1 reset 1 -prove zeroed 1 -prove read_same 1' if check=='reset' else '-set-at 1 same 1 -prove same 1 -prove read_same 1'
            log=invoke(name+'-'+check,f'read_verilog -sv -DSYNTHESIS -noautowire gold.v {name}-probe.v miter.v\nhierarchy -check -top miter; proc; flatten; opt; check -assert; sat -seq 2 -prove-skip 1 {extra} miter');good='SAT proof finished - no model found: SUCCESS!';bad='SAT proof finished - model found: FAIL!';need((log.count(good),log.count(bad))==((1,0) if name in ('deferred','direct_reads') else (0,1)),name+' unexpected proof');proof[name][check]='proved' if name in ('deferred','direct_reads') else 'counterexample'
    return dict(scope='Integer rename busy table; reset and one-step two-state inductive relational proof. Isolated xcup primitive depth; not placed timing, whole-SoC performance or elimination of other wakeup consumers.',base_kit_sha256=seal,production_sha256={k:h(v.encode()) for k,v in srcs.items()},derived_table_sha256={n:h(s.encode()) for n,s in [('deferred',base),('direct_reads',direct)]},late_wakeup_ports=list(FAST),logical_state_bits=128,read_ports=8,proofs=proof,mapping=maps,yosys_sha256=tools['yosys_sha256'],abc_sha256=tools['abc_sha256'])

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','fresh','yosys'):a.add_argument(n,type=Path)
    p=a.parse_args();r=run(p.kit.resolve(strict=True),p.fresh.resolve(),p.yosys.resolve(strict=True));(p.fresh/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r,indent=2))
