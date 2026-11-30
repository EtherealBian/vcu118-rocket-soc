#!/usr/bin/env python3
"""Qualify a speculative fetch-row candidate on the pinned recovery frontend and I-cache.

Generate test inputs outside the live kit. Compare a free late selector as well as
its actual F3 history producer. No clocks, timing constraints or RAMs are modeled.
"""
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

HERE = Path(__file__).resolve().parent
F = runpy.run_path(str(HERE/'test-mega-f3-history-compare.py'))
seals = runpy.run_path(str(HERE/'verify-mega-impl-inputs.py'))['seals']
need, one = F['check'], F['one']
h = lambda b: sha256(b).hexdigest()
P, C = 'BoomFrontend', 'ICache'
# Cut at the existing F1 indexed target (the same 40-bit expression in every arm).
ADDR = {'io_cpu_sfence_valid':1, 'io_cpu_sfence_bits_addr':39, 'io_cpu_redirect_flush':1,
        'io_cpu_redirect_pc':40, '_GEN_133':1, '_GEN_31':1, 's2_vpc':40, '_GEN_35':1,
        'f2_predicted_target':40, '_GEN_15':1, 'f1_do_redirect':1, 'f1_indexed_target':40,
        's1_vpc':40, '_GEN':1, 'f3_predicted_target':40, 'refill_one_beat':1, 'refill_row':8,
        'refill_done':1, 'refill_paddr':32}
OUT = {'pc':40, 'bank0':8, 'bank1':8, 'tag':6, 'bank_id_d':1}


def single(pattern, text):
    values = re.findall(pattern, text, flags=re.M)
    need(len(values) == 1, 'expected one match for '+pattern)
    return values[0]


def equation(name, source):
    return single(r'^\s*(?:assign|wire(?:\s+\[\d+:0\])?)\s+'+name+r'\s*=\s*([^;\n]+);', source)


def instance(source, kind, name):
    return single(r'^  '+kind+' '+name+r' \(([^;]*?)\n  \);', source)


def conn(block, name):
    return single(r'^\s*\.'+name+r'\s*\(([^;\n]+)\),?\s*$', block)


def clean(src):
    return '\n'.join(line.partition('//')[0].rstrip() for line in src.splitlines())


def alter(parent, child):
    rhs = equation('s0_vpc', parent)
    priority, normal = rhs.split(' : _GEN_133 ? ', 1)
    before, after = normal.rsplit(' : ', 1)
    need(before.startswith('(') and before.endswith(')') and after == 'f3_predicted_target', 'unexpected late mux')
    new = []
    for label, arm in [('a', before), ('b', after)]:
        pc, row = 'vcu_row_pc_'+label, 'vcu_rows_'+label
        new += [f'  wire [39:0] {pc} = {priority} : {arm};',
                f"  wire [15:0] {row} = {{{pc}[11:4] + {{7'h0, {pc}[3]}}, {pc}[11:4]}};"]
    parent = one(parent, '  assign s0_vpc = ', '\n'.join(new)+'\n  assign s0_vpc = ')
    childports = [('vcu_rows_a', '[15:0]', 'vcu_rows_a'), ('vcu_rows_b', '[15:0]', 'vcu_rows_b'), ('vcu_row_sel', '', '_GEN_133')]
    marker = '    .io_req_bits_addr               ('
    parent = one(parent, marker, ''.join(f'    .{n} ({v}),\n' for n,_,v in childports)+marker)
    marker = '  input  [38:0]  io_req_bits_addr,'
    child = one(child, marker, ''.join(f'  input {w} {n},\n' for n,w,_ in childports)+marker)
    for net,sl in [('writeAddr','15:8'), ('writeAddr_0','7:0')]:
        old = equation(net, child)
        # Refill wins in BOTH arms. The late selector can be the last decision;
        # no keep/dont_touch directives: the mapper is free to factor it again.
        new = f'vcu_row_sel ? (refill_one_beat ? _GEN : vcu_rows_a[{sl}]) : (refill_one_beat ? _GEN : vcu_rows_b[{sl}])'
        child = one(child, ' '+net+' = '+old+';', ' '+net+' = '+new+';')
    return parent, child


def ports(direction, names):
    return [direction+' '+(f'[{w-1}:0] ' if w>1 else '')+n for n,w in names.items()]


def consumer(parent, child, side):
    p,c = clean(parent),clean(child); ic = instance(p,C,'icache')
    def pc_rhs(n):
        return equation(n,p).replace('_GEN_1[f1_redirect_idx]','f1_indexed_target')
    body = ['wire [39:0] s0_vpc = '+pc_rhs('s0_vpc')+';', 'wire [38:0] io_req_bits_addr = '+conn(ic,'io_req_bits_addr')+';']
    if side:
        for n in ('vcu_row_pc_a','vcu_row_pc_b','vcu_rows_a','vcu_rows_b'):
            w = 40 if 'pc' in n else 16
            body.append(f'wire [{w-1}:0] {n} = '+pc_rhs(n)+';')
        for n in ('vcu_rows_a','vcu_rows_b','vcu_row_sel'):
            need(re.search(r'^  input\s+'+(r'\[15:0\]\s+' if n!='vcu_row_sel' else '')+n+',',c,re.M), 'wrong child input '+n)
            body.append(f"wire {'[15:0] ' if n!='vcu_row_sel' else ''}child_{n} = "+conn(ic,n)+';')
    body.append('assign pc = s0_vpc;')
    for bank,row in enumerate(('writeAddr','writeAddr_0')):
        names=[conn(instance(c,f'dataArrayB{bank}Way_{j}',f'dataArrayB{bank}Way_{j}'),'RW0_addr') for j in range(8)]
        need(names==[row]*8,'data way address not sourced from its bank')
        eq=re.sub(r'\b(vcu_rows_[ab]|vcu_row_sel)\b',r'child_\1',equation(names[0],c))
        body.append(f'assign bank{bank} = '+re.sub(r'\b_GEN\b','refill_row',eq)+';')
    body += ['wire [5:0] _tag_rdata_T = '+equation('_tag_rdata_T',c)+';', 'assign tag = '+conn(instance(c,'tag_array_0','tag_array'),'RW0_addr')+';',
             'assign bank_id_d = '+single(r'^\s*s1_bankid_REG <= ([^;\n]+);',c)+';']
    return '\n'.join(['module addr('+', '.join(ports('input',ADDR)+ports('output',OUT))+');',*body,'endmodule',''])


def combined(parent, addr, f3ref):
    f3 = F['extract'](parent); need(h(f3.encode()) == f3ref, 'upstream producer cut changed')
    inputs = {**F['INPUT'], **{k:v for k,v in ADDR.items() if k!='_GEN_133'}}
    results = {'f3_'+k:v for k,v in F['OUTPUT'].items()}; results.update(OUT)
    need(all(ADDR[k]==w for k,w in F['INPUT'].items() if k in ADDR),'shared input width')
    hist = [f'.{n}({n})' for n in F['INPUT']]+[f'.o{i}(f3_{n})' for i,n in enumerate(F['OUTPUT'])]
    path = [f'.{n}('+('f3_'+n if n=='_GEN_133' else n)+')' for n in {**ADDR,**OUT}]
    return (one(f3,'module top(','module hist(')+addr+'module top('+', '.join(ports('input',inputs)+ports('output',results))+');\n'
            +'hist u('+', '.join(hist)+');\naddr v('+', '.join(path)+');\nendmodule\n')


def mapping(mod, connected):
    pins=mod['ports']; roots={b for p in pins.values() if p['direction']=='input' for b in p['bits']}; drivers={}; kinds=Counter()
    for cell in mod['cells'].values():
        t=cell['type']; kinds[t]+=1; con=cell['connections']; pd=cell['port_directions']
        if t in ('CARRY4','CARRY8'):
            need(t=='CARRY4' and set(con)=={'CO','O','S','DI','CI','CYINIT'},'unhandled carry primitive')
            for i in range(4):
                dep=con['CI']+con['CYINIT']+con['DI'][:i]+con['S'][:i+1]
                for name,deps in [('O',dep),('CO',dep+con['DI'][i:i+1])]:
                    b=con[name][i]; need(b not in drivers,'multiple carry drivers'); drivers[b]=deps
        else:
            need(re.fullmatch(r'LUT[1-6]|MUXF[789]|INV|MUXCY|XORCY',t),'unexpected mapped cell '+t)
            out=[b for n in con if pd[n]=='output' for b in con[n]]; ins=[b for n in con if pd[n]=='input' for b in con[n]]
            need(len(out)==1 and ins and out[0] not in drivers,'bad primitive output'); drivers[out[0]]=ins
    groups={'all':roots, 'refill_beat':set(pins['refill_one_beat']['bits']), 'external_redirect_or_sfence':{pins[n]['bits'][0] for n in ('io_cpu_sfence_valid','io_cpu_redirect_flush')}}
    if connected: groups['eight_directions']={pins[n]['bits'][0] for n in F['PRED']}
    else: groups['late_select']=set(pins['_GEN_133']['bits'])
    out={}
    for g,starts in groups.items():
        @lru_cache(None)
        def depth(b):
            if b in starts:return 0
            if b in roots or b in ('0','1'):return -10000
            need(b in drivers,'undriven bit '+str(b));return 1+max(depth(i) for i in drivers[b])
        out[g]={}
        for n in OUT:
            ds=[depth(b) for b in pins[n]['bits']];out[g][n]=None if max(ds)<0 else max(ds)
        depth.cache_clear()
    return dict(cells=dict(sorted(kinds.items())),primitive_depth=out)


def run(kit,out,yosys):
    need(kit!=out and kit not in out.parents and out not in kit.parents and not out.exists(),'use a fresh disjoint directory');out.mkdir(mode=0o700)
    seal=seals(kit);need(h((kit/'CANDIDATE.sha256').read_bytes())==F['SEAL'],'wrong kit')
    ref=json.loads((HERE.parent/'docs/perf-mega175-f3-history.json').read_bytes());abc=Path(shutil.which('berkeley-abc')).resolve(strict=True)
    need(h(yosys.read_bytes())==ref['yosys_sha256'] and h(abc.read_bytes())==ref['abc_sha256'],'wrong tools')
    def leaf(n): return (kit/'rtl'/(n+'.sv')).read_bytes().decode()
    p,c=leaf(P),leaf(C); fast=F['derive'](F['prefix'](p)); need(h(fast.encode())==ref['derived_leaf_sha256']['prefix_and_compare'],'wrong prefix candidate')
    for j in range(8):
        for b in range(2):
            wrap=clean(leaf(f'dataArrayB{b}Way_{j}')); need(single(r'^\s*input\s+\[(\d+):0\]\s+RW0_addr,',wrap)=='7','wrapper address width')
            need(conn(instance(wrap,'dataArrayB0Way_0_ext','dataArrayB0Way_0_ext'),'RW0_addr')=='RW0_addr','wrapper rewired')
    prod={};proofs={}; maps={};srcids={}; cutids={}
    def write(n,s): (out/n).write_bytes(s.encode())
    def tool(n,cmd):
        write(n+'.ys',cmd+'\n'); log=out/(n+'.log')
        with log.open('xb') as f:subprocess.run([str(yosys),'-Q','-T','-s',n+'.ys'],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=220)
        return log.read_text()
    def prove(label,reference,case,top,good):
        cmd=f'read_verilog -noautowire {reference}.v; hierarchy -check -top {top}; proc; flatten; opt; rename {top} gold; design -stash g\nread_verilog -noautowire {case}.v; hierarchy -check -top {top}; proc; flatten; opt; rename {top} gate; design -copy-from g gold\nmiter -equiv -flatten gold gate cmp; hierarchy -check -top cmp; opt; check -assert; sat -prove trigger 0 cmp'
        text=tool('prove_'+label,cmd)
        need((text.count('SAT proof finished - no model found: SUCCESS!'),text.count('SAT proof finished - model found: FAIL!'))==((1,0) if good else (0,1)), 'unexpected SAT result '+label)
        proofs[label]='equivalent' if good else 'counterexample'
    def mapped(label,top):
        log=tool('map_'+label,f'read_verilog -noautowire {label}.v\nsynth_xilinx -family xcup -flatten -top {top}\ncheck -assert; write_json {label}.json')
        need(log.count('Running ABC command: berkeley-abc -s -f <abc-temp-dir>/abc.script 2>&1')==1,'unmatched mapper')
        maps[label]=mapping(json.loads((out/(label+'.json')).read_bytes())['modules'][top],top=='top')
    for n,parent,side in [('stock',p,False),('rows',p,True),('prefix',fast,False),('prefix_rows',fast,True)]:
        pp,cc = alter(parent,c) if side else (parent,c);prod[n]=(pp,cc)
        d=out/n;d.mkdir();write(n+'/'+P+'.sv',pp);write(n+'/'+C+'.sv',cc)
        srcids[n]={P:h(pp.encode()),C:h(cc.encode())}; addr=consumer(pp,cc,side); key='addr_'+n;write(key+'.v',addr);cutids[key]=h(addr.encode())
        whole=combined(pp,addr,ref['cut_sha256']['prefix_and_compare' if n.startswith('prefix') else 'stock']);key2='joined_'+n;write(key2+'.v',whole);cutids[key2]=h(whole.encode())
        if n in ('stock','rows'):
            if side:prove(key,'addr_stock',key,'addr',True)
            mapped(key,'addr')
        if n!='stock':prove(key2,'joined_stock',key2,'top',True)
        mapped(key2,'top')
    for n in ('prefix','prefix_rows'): need(cutids['addr_'+n]==cutids['addr_'+('rows' if n=='prefix_rows' else 'stock')],'inconsistent downstream cut')
    pp,cc=prod['rows']; muts={'swap_sideband':(one(pp,'.vcu_rows_b (vcu_rows_b)', '.vcu_rows_b (vcu_rows_a)'),cc),
       'bank0_no_increment':(one(pp,"vcu_row_pc_b[11:4] + {7'h0, vcu_row_pc_b[3]}", 'vcu_row_pc_b[11:4]'),cc),
       'refill_loses':(pp,one(cc,'(refill_one_beat ? _GEN : vcu_rows_b[7:0])','vcu_rows_b[7:0]')),
       'flush_loses':(one(pp,'vcu_row_pc_b = '+equation('vcu_row_pc_b',pp)+';', 'vcu_row_pc_b = f3_predicted_target;'),cc)}
    for n,(badp,badc) in muts.items():
        text=consumer(badp,badc,True);write(n+'.v',text);prove(n,'addr_stock',n,'addr',False)
    return dict(scope='Two-state combinational cut through both frontend/I-cache ports to 16 real way-address inputs (two unique rows), tag address, bank-select D and PC. F3 target, fallback controls and refill inputs at declared cuts. Primitive depths only, not routed, not timing or CoreMark.', kit_sha256=F['SEAL'], source_sha256=srcids, cut_sha256=cutids, yosys_sha256=ref['yosys_sha256'],abc_sha256=ref['abc_sha256'], data_way_consumers=[8,8], addr_outputs=OUT, upstream_outputs_bits=sum(F['OUTPUT'].values()),proofs=proofs,mapping=maps)


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','out','yosys'):a.add_argument(n,type=Path)
    v=a.parse_args();r=run(v.kit.resolve(strict=True),v.out.resolve(),v.yosys.resolve(strict=True));(v.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['proofs']))
