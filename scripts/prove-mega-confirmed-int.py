#!/usr/bin/env python3
"""Check actual integer-slot poison updates and specialize complete queue netlists under the proposed parent connections."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;C=runpy.run_path(str(HERE/'prepare-mega-confirmed-int.py'));need=C['need'];h=C['digest'];single=C['single'];TOP=C['TOP'];SLOT=C['SLOT']

def io(src,name):
    head=single(r'^module '+name+r'\(([\s\S]+?)^\);',src);ps=re.findall(r'^  (input|output)\s+(?:\[(\d+):0\]\s*)?(\w+)\s*,?\s*(?://.*)?$',head,re.M);need(len(ps)==len(re.findall(r'^  (?:input|output)\s',head,re.M)) and len({n for _,_,n in ps})==len(ps),'unparsed or duplicate module port');return [(d,int(w)+1 if w else 1,n) for d,w,n in ps]

def wrapper(src,name,unit,vals=None,observe=False):
    ports=io(src,name);decl=[];args=[]
    for direction,w,n in ports:
        if observe and direction=='output':continue
        decl.append(f'{direction} '+(f'[{w-1}:0] ' if w!=1 else '')+n);actual=n
        if vals is not None and n in vals:actual=vals[n]
        args.append(f'.{n}({actual})')
    if observe:
        for n in ('clean_poison','inert_miss'):decl.append('output '+n);args.append(f'.{n}({n})')
    return 'module '+unit+'('+', '.join(decl)+');\n'+name+' dut('+', '.join(args)+');\nendmodule\n'

def slot_proof(src):
    # Root the comparison in each original use of the miss input; the rest of
    # the unextracted production slot is still clocked by the SAT solver.
    txt=single(r'^(module VcuIntMissSlot\([\s\S]*?^endmodule)',src);uses=[l.partition('//')[0].strip() for l in txt.splitlines() if re.search(r'\bio_ldspec_miss\b',l.partition('//')[0]) and not l.strip().startswith('input')];names=[]
    for u in uses:names.append(single(r'^(?:wire\s+|assign )(\w+)\s*=',u))
    need(set(names)=={'_GEN_2','_GEN_7','_GEN_8','io_will_be_valid'} and len(names)==4,'unaccounted slot use of miss');eq=[]
    for n,row in zip(names,uses):
        original=row.split(' = ',1)[1].rstrip(';');eq.append(f"({n} == ("+original.replace('io_ldspec_miss',"1'b0")+'))')
    txt=txt.replace('module '+SLOT+'(','module '+SLOT+'(\n  output clean_poison, output inert_miss,',1);txt=txt.replace('endmodule','  assign clean_poison = ~(p1_poisoned | p2_poisoned | vcu_poison);\n  assign inert_miss = '+' & '.join(eq)+';\nendmodule');orig=single(r'^(module VcuIntMissSlot\([\s\S]*?^endmodule)',src);return txt+'\n'+wrapper(orig,SLOT,'slot_probe',observe=True)

def stats(mod,spec):
    pins=mod['ports'];roots=[b for p in pins.values() if p['direction']=='input' for b in p['bits']];need(all(isinstance(b,int) for b in roots) and len(roots)==len(set(roots)),'constant or aliased external inputs');cells=mod['cells'];kind=Counter(c['type'] for c in cells.values());need(all(n.startswith('$') for n in kind),'unflattened logic');dest=Counter()
    for c in cells.values():
        for n,vals in c['connections'].items():
            if c['port_directions'][n]=='input':dest.update(b for b in vals if isinstance(b,int))
    for p in pins.values():
        if p['direction']=='output':dest.update(b for b in p['bits'] if isinstance(b,int))
    inputs=['io_ld_miss','io_spec_ld_wakeup_0_valid','io_spec_ld_wakeup_1_valid','io_wakeup_ports_0_valid','io_wakeup_ports_1_valid'];fan={n:dest[pins[n]['bits'][0]] for n in inputs};poison=[n for n in pins if re.fullmatch(r'io_iss_uops_[0-9]+_iw_p[12]_poisoned',n)];zero=sum(pins[n]['bits']==['0'] for n in poison);need(len(poison)==(4 if spec=='memory' else 8) and all(fan[n]>0 for n in inputs[-2:]),'missing issue or confirmed wakeup path');need((fan['io_ld_miss']==0 and zero==len(poison)) if spec=='confirmed' else (fan['io_ld_miss']>0 and zero==0 and all(len(pins[n]['bits'])==1 and isinstance(pins[n]['bits'][0],int) for n in poison)),'unexpected cancellation dependence: '+str((fan,zero)));return dict(yosys_cells=len(cells),port_count=len(pins),output_bits=sum(len(p['bits']) for p in pins.values() if p['direction']=='output'),direct_generic_input_pin_uses=fan,issue_poison_bits=len(poison),constant_zero_issue_poison_bits=zero)

def run(base,kit,y,out):
    record=json.loads((HERE.parent/'docs/perf-mega175-confirmed-int.json').read_bytes());need(C['assemble'](base,kit,True)==record,'mismatched candidate');proof=json.loads((HERE.parent/'docs/perf-mega175-deferred-busy.json').read_bytes());need(h(y.read_bytes())==proof['yosys_sha256'],'wrong Yosys');need(not out.exists() and all(out!=p and out not in p.parents and p not in out.parents for p in (base,kit)),'new disjoint directory required');out.mkdir(mode=0o700)
    q=(kit/'rtl/IssueUnitCollapsing_2.sv').read_bytes().decode();mem=(kit/'rtl/IssueUnitCollapsing_1.sv').read_bytes().decode();ms=(kit/'rtl/IssueSlot_32.sv').read_bytes().decode();core=(kit/C['CORE']).read_bytes().decode();old=(base/C['CORE']).read_bytes().decode();need(q.count('module '+SLOT+'(')==1 and len(re.findall(r'^  '+SLOT+r' slots_\d+ \(',q,re.M))==40 and len(re.findall(r'^  IssueSlot_32 slots_\d+ \(',mem,re.M))==24,'unexpected slot count')
    def write(n,s):(out/n).write_bytes(s.encode())
    def invoke(n,cmd):
        write(n+'.ys',cmd+'\n');p=out/(n+'.log')
        with p.open('xb') as f:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=420)
        return p.read_text()
    z="1'h0";formal={};text=slot_proof(q);write('slot-proof.v',text);prefix='read_verilog -sv -DSYNTHESIS -noautowire slot-proof.v; hierarchy -check -top slot_probe; proc; flatten; opt; check -assert; sat -seq 2 -prove-skip 1 '
    for case,args,ok in [('both_off','-set io_spec_ld_wakeup_0_valid 0 -set io_spec_ld_wakeup_1_valid 0 -prove clean_poison 1',True),('miss_inert','-set io_spec_ld_wakeup_0_valid 0 -set io_spec_ld_wakeup_1_valid 0 -set io_in_uop_bits_iw_p1_poisoned 0 -set io_in_uop_bits_iw_p2_poisoned 0 -prove inert_miss 1',True),('lane0_still_on','-set io_spec_ld_wakeup_1_valid 0 -prove clean_poison 1',False),('lane1_still_on','-set io_spec_ld_wakeup_0_valid 0 -prove clean_poison 1',False),('incoming_poison_not_zero','-set io_spec_ld_wakeup_0_valid 0 -set io_spec_ld_wakeup_1_valid 0 -prove inert_miss 1',False)]:
        lg=invoke(case,prefix+args+' slot_probe');need((lg.count('SAT proof finished - no model found: SUCCESS!'),lg.count('SAT proof finished - model found: FAIL!'))==((1,0) if ok else (0,1)),'unexpected SAT '+case);formal[case]='proved' if ok else 'counterexample'
    write('integer.sv',q);write('memory.sv',mem);write('memory-slot.sv',ms);cases={};wrappers={}
    for label,source,unit,which,owner in [('confirmed',q,TOP,'int_issue_unit',core),('reference',q,TOP,'int_issue_unit',old),('memory',mem,'IssueUnitCollapsing_1','mem_issue_unit',core)]:
        block=C['block'](owner,unit,which);vals={}
        for i in range(2):
            n=f'io_spec_ld_wakeup_{i}_valid';v=C['pin'](block,n);need(v==(z if label=='confirmed' else f'io_lsu_spec_ld_wakeup_{i}_valid'),'different specialization');vals[n]=z if v==z else n
        need(C['pin'](block,'io_ld_miss')=='io_lsu_ld_miss','miss silently replaced');w=wrapper(source,unit,'audit',vals=vals);write(label+'-wrapper.v',w);wrappers[label]=h(w.encode());inputs='memory-slot.sv memory.sv' if label=='memory' else 'integer.sv'
        lg=invoke(label,f'read_verilog -sv -DSYNTHESIS -noautowire {inputs} {label}-wrapper.v; hierarchy -check -top audit; proc; opt; flatten; opt -full; check -assert; write_json {label}.json');need('Executing JSON backend' in lg,'missing netlist');cases[label]=stats(json.loads((out/(label+'.json')).read_bytes())['modules']['audit'],label)
    return dict(scope='Complete 40-slot integer/24-slot memory queues after generic synthesis with actual parent qualifiers. Slot SAT and pin uses only; not placed fanout, whole-core equivalence, routed delay or throughput.',candidate_sha256=record['candidate_sha256'],proofs=formal,slot_proof_sha256=h(text.encode()),source_sha256={n:h(s.encode()) for n,s in [('integer_queue_and_slot',q),('memory_queue',mem),('memory_slot',ms)]},all_port_wrapper_sha256=wrappers,queues=cases,yosys_sha256=proof['yosys_sha256'])

def review(base,kit,y,out):
    r=json.loads((out/'result.json').read_bytes());rec=json.loads((HERE.parent/'docs/perf-mega175-confirmed-int.json').read_bytes());need(C['assemble'](base,kit,True)==rec and r['candidate_sha256']==rec['candidate_sha256'] and h(y.read_bytes())==r['yosys_sha256'],'wrong review inputs');q=(kit/'rtl/IssueUnitCollapsing_2.sv').read_bytes();mq=(kit/'rtl/IssueUnitCollapsing_1.sv').read_bytes();slot=(kit/'rtl/IssueSlot_32.sv').read_bytes();need((out/'integer.sv').read_bytes()==q and (out/'memory.sv').read_bytes()==mq and (out/'memory-slot.sv').read_bytes()==slot,'stale queue source');test=slot_proof(q.decode()).encode();need((out/'slot-proof.v').read_bytes()==test and h(test)==r['slot_proof_sha256'],'stale slot probe')
    for n,outcome in [('both_off',True),('miss_inert',True),('lane0_still_on',False),('lane1_still_on',False),('incoming_poison_not_zero',False)]:
        text=(out/(n+'.log')).read_text();need((text.count('SAT proof finished - no model found: SUCCESS!'),text.count('SAT proof finished - model found: FAIL!'))==((1,0) if outcome else (0,1)) and r['proofs'][n]==('proved' if outcome else 'counterexample'),'unmatched SAT decision')
    for case in ('reference','confirmed','memory'):
        source=mq if case=='memory' else q;unit='IssueUnitCollapsing_1' if case=='memory' else TOP;inst='mem_issue_unit' if case=='memory' else 'int_issue_unit';parent=((base if case=='reference' else kit)/C['CORE']).read_bytes().decode();b=C['block'](parent,unit,inst);vals={}
        for i in range(2):
            n=f'io_spec_ld_wakeup_{i}_valid';actual=C['pin'](b,n);expected="1'h0" if case=='confirmed' else f'io_lsu_spec_ld_wakeup_{i}_valid';need(actual==expected and C['pin'](b,'io_ld_miss')=='io_lsu_ld_miss','wrong parent binding');vals[n]=actual if case=='confirmed' else n
        w=wrapper(source.decode(),unit,'audit',vals=vals).encode();need((out/(case+'-wrapper.v')).read_bytes()==w and h(w)==r['all_port_wrapper_sha256'][case],'different top wrapper');sources='memory-slot.sv memory.sv' if case=='memory' else 'integer.sv';script=f'read_verilog -sv -DSYNTHESIS -noautowire {sources} {case}-wrapper.v; hierarchy -check -top audit; proc; opt; flatten; opt -full; check -assert; write_json {case}.json';need((out/(case+'.ys')).read_text().strip()==script,'different synthesis commands');lg=(out/(case+'.log')).read_text();need('found and reported 0 problems.' in lg and 'Executing JSON backend' in lg and 'ERROR:' not in lg,'tool run failed');net=json.loads((out/(case+'.json')).read_bytes());need(set(net['modules'])=={'audit'} and 'Yosys 0.9' in net['creator'],'wrong flattened netlist');m=net['modules']['audit'];need(stats(m,case)==r['queues'][case],'summary disagrees with raw netlist')
        if case=='confirmed':
            m['ports']['io_ld_miss']['bits']=['0']
            try:stats(m,case)
            except ValueError as e:need(str(e)=='constant or aliased external inputs','wrong negative rejection')
            else:raise ValueError('a constant miss input was accepted as an independent input')
    return r

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('base','candidate','yosys','out'):p.add_argument(k,type=Path)
    p.add_argument('--check-existing',action='store_true');a=p.parse_args()
    if a.check_existing:review(a.base.resolve(strict=True),a.candidate.resolve(strict=True),a.yosys.resolve(strict=True),a.out.resolve(strict=True));print('Actual complete-queue netlists, sources, native decisions and raw pin uses rechecked');raise SystemExit(0)
    r=run(a.base.resolve(strict=True),a.candidate.resolve(strict=True),a.yosys.resolve(strict=True),a.out.resolve());(a.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['queues']))
