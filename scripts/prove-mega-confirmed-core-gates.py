#!/usr/bin/env python3
"""Trace the explicit LSU miss gates beyond the confirmed-only integer queue into wakeup / register read."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;C=runpy.run_path(str(HERE/'prepare-mega-confirmed-int.py'));need=C['need'];one=C['single'];pin=C['pin'];block=C['block'];h=C['digest']

def gates(core):
    iq=block(core,C['TOP'],'int_issue_unit');mq=block(core,'IssueUnitCollapsing_1','mem_issue_unit');rr=block(core,'RegisterRead_1','iregister_read');rename=block(core,'RenameStage','rename_stage');ports={}; locals_={};ints=[];mem=[];poison=[]
    def rhs(n):return one(r'^  wire\s+'+re.escape(n)+r' = ([^;]+);',core)
    for i in range(4):
        mask=f'_iregister_read_io_iss_valids_{i+2}_T';lhs=[f'_int_issue_unit_io_iss_uops_{i}_iw_p{k}_poisoned' for k in (1,2)];need(rhs(mask)==' | '.join(lhs),'unexpected poison composition');locals_[mask]=rhs(mask);poison.extend(lhs)
        for k,n in enumerate(lhs,1):need(pin(iq,f'io_iss_uops_{i}_iw_p{k}_poisoned')==n,'wrong producer lane')
        fast='fast_wakeup'+('_'+str(i) if i else '')+'_valid';ints += [rhs(fast),pin(rr,f'io_iss_valids_{i+2}')];need(all(x.endswith(f'& ~(io_lsu_ld_miss & {mask})') for x in ints[-2:]),'wrong integer gating');need(pin(rename,'io_wakeups_'+str(2*i+2)+'_valid')==fast,'wrong rename fast-wakeup destination')
    for i in range(2):
        mem.append(pin(rr,f'io_iss_valids_{i}'));need('io_lsu_ld_miss' in mem[-1] and all(pin(mq,f'io_iss_uops_{i}_iw_p{k}_poisoned') in mem[-1] for k in (1,2)),'wrong memory gating')
    uses=[line.partition('//')[0].strip() for line in core.splitlines() if re.search(r'\bio_lsu_ld_miss\b',line.partition('//')[0])];need(len(uses)==13 and sum(l.startswith('.io_ld_miss ') for l in uses)==2 and sum(l.startswith('input ') for l in uses)==1,'unaccounted explicit use of LSU miss')
    exprs=ints+mem+list(locals_.values()); terms=sorted(set(n for exp in exprs for n in re.findall(r'\b[A-Za-z_]\w*',re.sub(r"\d+'[hdb][0-9a-fA-F]+",'0',exp)))-set(locals_)-{'io_lsu_ld_miss'})
    for n in terms:
        width=one(r'^  wire\s+(?:\[(\d+):0\]\s*)?'+re.escape(n)+r';',core);ports[n]=int(width)+1 if width else 1
    pref=['input '+(f'[{w-1}:0] ' if w>1 else '')+n for n,w in ports.items()]
    unit='module gates('+', '.join(pref+['input io_lsu_ld_miss','output [7:0] ints','output [1:0] mem'])+');\n'+'\n'.join('wire '+n+' = '+s+';' for n,s in locals_.items())+'\nassign ints = {'+', '.join(reversed(ints))+'};\nassign mem = {'+', '.join(reversed(mem))+'};\nendmodule\n'
    rows=['module compare('+', '.join(pref+['output integer_same','output [1:0] memory_delta'])+');','wire [7:0] i0,i1;wire [1:0] m0,m1;'];shared=', '.join('.'+n+'('+n+')' for n in ports)
    for i in (0,1):rows.append(f"gates u{i}({shared},.io_lsu_ld_miss(1'b{i}),.ints(i{i}),.mem(m{i}));")
    rows+=['assign integer_same = (i0==i1);assign memory_delta = m0 ^ m1; endmodule',''];return unit+'\n'.join(rows),poison

def run(base,kit,net,out,y):
    rec=json.loads((HERE.parent/'docs/perf-mega175-confirmed-int.json').read_bytes());need(C['assemble'](base,kit,True)==rec,'wrong design');r=json.loads(net.read_bytes());need(r['candidate_sha256']==rec['candidate_sha256'] and r['yosys_sha256']==h(y.read_bytes()) and r['queues']['confirmed']['constant_zero_issue_poison_bits']==8 and r['queues']['memory']['constant_zero_issue_poison_bits']==0,'wrong queue model');need(not out.exists() and all(out!=p and out not in p.parents and p not in out.parents for p in (base,kit)),'fresh output required');out.mkdir(mode=0o700)
    core=(kit/C['CORE']).read_bytes().decode();text,bits=gates(core);(out/'gates.v').write_text(text);formal={}
    def invoke(n,args):
        cmd='read_verilog -noautowire gates.v; hierarchy -check -top compare; proc; flatten; opt; check -assert; sat '+args+' compare\n';(out/(n+'.ys')).write_text(cmd)
        with (out/(n+'.log')).open('xb') as f:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=90)
        return (out/(n+'.log')).read_text()
    constraints=' '.join('-set '+n+' 0' for n in bits);lg=invoke('int_equiv',constraints+' -prove integer_same 1');need(lg.count('SAT proof finished - no model found: SUCCESS!')==1,'miss still changes integer gates');formal['all_eight_integer_gates_equal']=True
    for i in (0,1):
        lg=invoke('mem_dep_'+str(i),constraints+' -set memory_delta '+str(1<<i)+' -show memory_delta');need(lg.count('SAT solving finished - model found:')==1,'missing independent memory-lane witness')
    for i,n in enumerate(bits):
        lg=invoke('leave_poison_'+str(i),' '.join('-set '+other+' 0' for other in bits if other!=n)+' -prove integer_same 1');need(lg.count('SAT proof finished - model found: FAIL!')==1,'dropped poison bit not detected')
    formal.update(independent_memory_lane_witnesses=2,unconstrained_integer_poison_negatives=8);return dict(scope='Explicit post-queue io_lsu_ld_miss gates only: four integer fast wakes + four integer register-read lanes; two memory register-read lanes remain miss-sensitive. No end-to-end timing claim.',candidate_sha256=rec['candidate_sha256'],queue_analysis_sha256=h(net.read_bytes()),cut_sha256=h(text.encode()),formal=formal)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ('base','kit','queue_result','out','yosys'):ap.add_argument(n,type=Path)
    a=ap.parse_args();r=run(a.base.resolve(strict=True),a.kit.resolve(strict=True),a.queue_result.resolve(strict=True),a.out.resolve(),a.yosys.resolve(strict=True));(a.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['formal']))
