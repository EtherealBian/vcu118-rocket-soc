#!/usr/bin/env python3
"""Clock two complete 40-slot issue queues; compare live miss to miss=0 under the proposed specialization."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;P=runpy.run_path(str(HERE/'prepare-mega-confirmed-int.py'));T=runpy.run_path(str(HERE/'test-mega-miss-clocked.py'));need=P['need'];h=P['digest'];U=P['TOP']

def one(s,a,b):need(s.count(a)==1,'changed test template '+a[:50]);return s.replace(a,b)

def fixture(unit,core,case):
    tb=T['bench'](unit);tb=one(tb,'CandidateQueue v(',U+' v(');block=P['block'](core,U,'int_issue_unit');sel=[P['pin'](block,f'io_spec_ld_wakeup_{i}_valid') for i in range(2)];need(sel==["1'h0","1'h0"],'not candidate settings')
    for inst in ('g','v'):
        a=U+' '+inst+'(';row=next(r for r in tb.splitlines() if r.startswith(a));updated=row
        for i in range(2):
            name=f'io_spec_ld_wakeup_{i}_valid';pin=name if case=='restore'+str(i) else sel[i];updated=one(updated,f'.{name}({name})',f'.{name}({pin})')
        if inst=='v':updated=one(updated,'.io_ld_miss(io_ld_miss)',".io_ld_miss(1'b0)")
        tb=one(tb,row,updated)
    qualifier="(^g_control===1'bx)||(^g_moves===1'bx)||(^g_keeps===1'bx)";tb=one(tb,'if('+qualifier+'||g_control!==v_control',"if("+qualifier+"||(^v_control===1'bx)||(^v_moves===1'bx)||(^v_keeps===1'bx)) $fatal(1,\"unknown control\"); if(g_control!==v_control")
    for i in range(4):
        pat=f"if(g.io_iss_valids_{i} && ((^g_payload{i} === 1'bx) || g_payload{i} !== v_payload{i}))";rep=f"if(g.io_iss_valids_{i} && ((^g_payload{i} === 1'bx) || (^v_payload{i} === 1'bx))) $fatal(1,\"unknown issued payload\"); if(g.io_iss_valids_{i} && g_payload{i} !== v_payload{i})";tb=one(tb,pat,rep)
    cnt='ordinary0,ordinary1,request0,request1';tb=one(tb,'integer t,j,issued,rescues,both8;', 'integer t,j,issued,rescues,both8,'+cnt+';');tb=one(tb,"issued=0;rescues=0;both8=0;","issued=0;rescues=0;both8=0;ordinary0=0;ordinary1=0;request0=0;request1=0;");tb=one(tb,'issued=issued+', 'ordinary0=ordinary0+io_wakeup_ports_0_valid;ordinary1=ordinary1+io_wakeup_ports_1_valid;request0=request0+io_spec_ld_wakeup_0_valid;request1=request1+io_spec_ld_wakeup_1_valid;issued=issued+')
    if case=='confirmed':
        pois=[f'g.slots_{i}.p{p}_poisoned' for i in range(40) for p in (1,2)]+[f'g.io_iss_uops_{i}_iw_p{p}_poisoned' for i in range(4) for p in (1,2)]
        tb=one(tb,'end endtask\ninitial begin',"if ({"+','.join(pois)+"} !== 88'b0) $fatal(1,\"unexpected poison\");end endtask\ninitial begin")
    tb=one(tb,'issued<200 || rescues==0 || both8==0','issued<200 || rescues!=0 || both8!=0 || ordinary0<10 || ordinary1<10 || request0<100 || request1<100');tb=one(tb,'$display("QUEUE_CLOCKED_MATCH 1200 %0d %0d %0d",issued,rescues,both8);','$display("CONFIRMED_INT_MATCH 1200 %0d %0d %0d %0d %0d %0d",issued,rescues,ordinary0,ordinary1,request0,request1);');return tb

def run(base,kit,iv,out):
    rec=json.loads((HERE.parent/'docs/perf-mega175-confirmed-int.json').read_bytes());need(P['assemble'](base,kit,True)==rec,'wrong candidate');need(not out.exists() and all(out!=v and out not in v.parents and v not in out.parents for v in (base,kit,iv)),'fresh disjoint output required');out.mkdir(mode=0o700);q=(kit/'rtl/IssueUnitCollapsing_2.sv').read_bytes();core=(kit/P['CORE']).read_bytes().decode();(out/'queue.sv').write_bytes(q);ivl=iv/'usr/bin/iverilog';vvp=iv/'usr/bin/vvp';lib=iv/'usr/lib/x86_64-linux-gnu/ivl';cert=json.loads((HERE.parent/'docs/perf-mega175-freelist-clocked.json').read_bytes());need(h(ivl.read_bytes())==cert['iverilog_sha256'] and h(vvp.read_bytes())==cert['vvp_sha256'],'simulator changed');rows={}
    for name in ('confirmed','restore0','restore1'):
        f=name+'.sv';s=fixture(q.decode(),core,name);(out/f).write_bytes(s.encode());
        with (out/(name+'-compile.log')).open('xb') as log:subprocess.run([ivl,'-B',lib,'-g2012','-DSYNTHESIS','-s','tb','-o',name+'.vvp','queue.sv',f],cwd=out,check=True,stdout=log,stderr=subprocess.STDOUT,timeout=180)
        proc=subprocess.run([vvp,'-M',lib,name+'.vvp'],cwd=out,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240);(out/(name+'-sim.log')).write_bytes(proc.stdout);text=proc.stdout.decode().strip();r=dict(fixture_sha256=h(s.encode()))
        if name=='confirmed':
            m=re.fullmatch('CONFIRMED_INT_MATCH 1200 '+r'(\d+) (\d+) (\d+) (\d+) (\d+) (\d+)',text);need(proc.returncode==0 and m,'incomplete positive clocked test: '+text[-200:]);r.update(zip(('issued_lane_samples','miss_sensitive_moves','ordinary_load_wake_input0','ordinary_load_wake_input1','external_spec_wake0','external_spec_wake1'),map(int,m.groups())))
        else:
            m=re.fullmatch(r'(QUEUE_CLOCK_MISMATCH|ISSUE_PAYLOAD_MISMATCH) t=\s*(\d+)(?: lane=\d+)?',text);need(proc.returncode in (2,3) and m and int(m[2])<1200,'single-lane negative did not diverge with known data: '+text[-200:]);r.update(rejected=m[1],first_cycle=int(m[2]))
        rows[name]=r;print(name,r,flush=True)
    return dict(scope='Directed/random 1200-clock differential for disabled speculative integer wakeups: live vs clamped miss. 40 original integer slots and four issue outputs. This is not an equivalence test between speculative and non-speculative scheduling.',candidate_sha256=rec['candidate_sha256'],queue_sha256=h(q),iverilog_sha256=cert['iverilog_sha256'],vvp_sha256=cert['vvp_sha256'],cases=rows)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('base','kit','iverilog','out'):a.add_argument(n,type=Path)
    p=a.parse_args();r=run(p.base.resolve(strict=True),p.kit.resolve(strict=True),p.iverilog.resolve(strict=True),p.out.resolve());(p.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode())
