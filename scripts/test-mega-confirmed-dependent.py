#!/usr/bin/env python3
"""Measure issue-edge ordering on a single blocked dependent with early, false and confirmed wakes."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;Q=runpy.run_path(str(HERE/'prove-mega-confirmed-int.py'));C=Q['C'];need=Q['need'];h=Q['h'];U=Q['TOP']

def fixture(src,core):
    ports=Q['io'](src,U);inputs=[(w,n) for d,w,n in ports if d=='input'];p=C['block'](core,U,'int_issue_unit');rows=['`timescale 1ns/1ps','module tb;','integer t,sp,wb,op,failed,j,countg,counta,atg,ata,beforemiss,hitcases=0,misscases=0;reg [6:0] tag;']+[f'reg '+(f'[{w-1}:0] ' if w>1 else '')+n+';' for w,n in inputs]
    for inst in ['g','a']:
        args=[]
        for _,n in inputs:
            actual=n
            if inst=='a' and n in ('io_spec_ld_wakeup_0_valid','io_spec_ld_wakeup_1_valid'):
                actual=C['pin'](p,n);need(actual=="1'h0",'wrong parent specialization')
            args.append(f'.{n}({actual})')
        rows.append(f'{U} {inst}('+', '.join(args)+');');rows.append(f'wire [3:0] valid_{inst}={{'+', '.join(f'{inst}.io_iss_valids_{i}' for i in reversed(range(4)))+'};');rows.append(f'wire [1:0] poison_{inst}={{{inst}.io_iss_uops_0_iw_p2_poisoned,{inst}.io_iss_uops_0_iw_p1_poisoned}};')
    rows+=['task tick;begin #1;clock=1;#1;clock=0;#1;end endtask','initial begin']+[n+"='0;" for _,n in inputs]
    rows+=['for (sp=0;sp<2;sp=sp+1) for(wb=0;wb<2;wb=wb+1) for(op=0;op<2;op=op+1) for(failed=0;failed<2;failed=failed+1)begin',
      'reset=1;io_dis_uops_0_valid=0;io_spec_ld_wakeup_0_valid=0;io_spec_ld_wakeup_1_valid=0;io_wakeup_ports_0_valid=0;io_wakeup_ports_1_valid=0;io_ld_miss=0;repeat(4)tick;reset=0;repeat(2)tick;',
      "io_fu_types_0=1;io_dis_uops_0_bits_uopc=1;io_dis_uops_0_bits_fu_code=1;io_dis_uops_0_bits_lrs1_rtype=0;io_dis_uops_0_bits_lrs2_rtype=0;io_dis_uops_0_bits_prs1=17;io_dis_uops_0_bits_prs2=31;io_dis_uops_0_bits_pdst=50;io_dis_uops_0_bits_rob_idx=7'd83;tag=(op==0)?7'd17:7'd31;io_dis_uops_0_bits_prs1_busy=(op==0);io_dis_uops_0_bits_prs2_busy=(op==1);counta=0;countg=0;atg=-1;ata=-1;beforemiss=0;",
      'for(t=0;t<12;t=t+1)begin io_dis_uops_0_valid=(t==0);io_ld_miss=0;io_spec_ld_wakeup_0_valid=(sp==0 && (t==1 || t==3));io_spec_ld_wakeup_1_valid=(sp==1 && (t==1 || t==3));io_spec_ld_wakeup_0_bits=(t==1)?7\'d61:tag;io_spec_ld_wakeup_1_bits=io_spec_ld_wakeup_0_bits;',
      'io_wakeup_ports_0_valid=(wb==0 && (t==2||t==6));io_wakeup_ports_1_valid=(wb==1 && (t==2||t==6));io_wakeup_ports_0_bits_pdst=(t==2)?7\'d62:tag;io_wakeup_ports_1_bits_pdst=io_wakeup_ports_0_bits_pdst;#2;',
      'if(t==0 && ({g.io_dis_uops_0_ready,a.io_dis_uops_0_ready}!==2\'b11)) $fatal(1,"not accepted by both queues");',
      'if(t==4)begin if(valid_g!==4\'b0001 || poison_g!==(2\'b01<<op) || valid_a!==0) $fatal(1,"no early differential t=%d op=%d valid=%h/%h poison=%h",t,op,valid_g,valid_a,poison_g);beforemiss=1;io_ld_miss=failed;#1;end',
      'if ((^valid_a)===1\'bx || (^valid_g)===1\'bx || valid_a[3:1]!==0 || valid_g[3:1]!==0) $fatal(1,"unexpected grant");']
    for n in ['g','a']:
        rows += [f'if(valid_{n}[0])begin if({n}.io_iss_uops_0_rob_idx!==7\'d83 || {n}.io_iss_uops_0_prs1!==7\'d17 || {n}.io_iss_uops_0_prs2!==7\'d31 || (^poison_{n})===1\'bx) $fatal(1,"wrong or unknown payload");',f'if (!(io_ld_miss && (|poison_{n}))) begin count{n}=count{n}+1;at{n}=t;end end']
    rows+=['tick;end', 'if(countg!=1 || counta!=1 || atg!=(failed?7:4) || ata!=7 || !beforemiss) $fatal(1,"wrong acceptance sp/wb/op/fail=%0d/%0d/%0d/%0d old=%0d@%0d new=%0d@%0d",sp,wb,op,failed,countg,atg,counta,ata);if(failed)misscases=misscases+1;else hitcases=hitcases+1;end','if(hitcases!=8 || misscases!=8)$fatal(1,"bad coverage");$display("CONFIRMED_DIRECTED early_ok=8 canceled=8 ref_success=4 ref_canceled=7 confirmed_both=7");$finish;end endmodule',''];return '\n'.join(rows)

def run(base,kit,iv,out):
    ref=json.loads((HERE.parent/'docs/perf-mega175-confirmed-int.json').read_bytes());need(C['assemble'](base,kit,True)==ref and not out.exists() and all(out!=v and out not in v.parents and v not in out.parents for v in (base,kit,iv)),'wrong kit or stale output');out.mkdir(mode=0o700); src=(kit/'rtl/IssueUnitCollapsing_2.sv').read_bytes();f=fixture(src.decode(),(kit/C['CORE']).read_bytes().decode());(out/'queue.sv').write_bytes(src);(out/'tb.sv').write_bytes(f.encode());usr=iv/'usr';ivl=usr/'bin/iverilog';vvp=usr/'bin/vvp';lib=usr/'lib/x86_64-linux-gnu/ivl';pins=json.loads((HERE.parent/'docs/perf-mega175-confirmed-int-clocked.json').read_bytes());need(h(src)==pins['queue_sha256'] and h(ivl.read_bytes())==pins['iverilog_sha256'] and h(vvp.read_bytes())==pins['vvp_sha256'],'wrong source or simulator')
    for name,cmd in [('compile',[ivl,'-B',lib,'-g2012','-DSYNTHESIS','-s','tb','-o','run.vvp','queue.sv','tb.sv']),('sim',[vvp,'-M',lib,'run.vvp'])]:
        with (out/(name+'.log')).open('xb') as file:subprocess.run(cmd,cwd=out,stdout=file,stderr=subprocess.STDOUT,check=True,timeout=150)
    need((out/'sim.log').read_text().strip()=='CONFIRMED_DIRECTED early_ok=8 canceled=8 ref_success=4 ref_canceled=7 confirmed_both=7','missing directed verdict');return dict(scope='Complete integer queue pair. External synthetic stimulus: dispatch at cycle 0, early load indication at 3, optional rejection at 4, ordinary completion at 6. Captures issued at register-read accept boundary, not ROB retirement or workload timing.',candidate_sha256=ref['candidate_sha256'],cases=16,accepted_once_per_case=True,issue_accept_cycles_relative_to_dispatch=dict(reference_early_correct=4,reference_early_rejected=7,confirmed_integer_both=7),fixture_sha256=h(f.encode()),queue_sha256=h(src))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('base','candidate','iverilog','out'):p.add_argument(n,type=Path)
    a=p.parse_args();r=run(a.base.resolve(strict=True),a.candidate.resolve(strict=True),a.iverilog.resolve(strict=True),a.out.resolve());(a.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r))
