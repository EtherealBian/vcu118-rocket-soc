#!/usr/bin/env python3
"""Run/review a matched OOC comparison of the original and direct-read BOOM rename tables."""
import argparse
import csv
import ctypes as C
from collections import Counter
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time
from xml.etree import ElementTree as ET
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
B=runpy.run_path(str(HERE/'test-mega-deferred-busy.py')); J=runpy.run_path(str(HERE/'run-build-until.py')); mem=runpy.run_path(str(HERE/'run-mega-mshr-resume.py'))['memory']
need=B['need']; TOP='busy_boundary'; PART='xcvu9p-flga2104-2L-e'; CASES=('stock','direct_reads'); STAGES=('synth','place','route'); DCPS=('optimized.dcp','placed.dcp','routed.dcp');DRIVER=HERE/'implement-mega-busy-boundary.tcl'

def h(p):return sha256(p.read_bytes()).hexdigest()
def put(p,b):
    with p.open('xb') as f:f.write(b if isinstance(b,bytes) else b.encode())

def sources(kit):
    proof=json.loads((HERE.parent/'docs/perf-mega175-deferred-busy.json').read_bytes());need(h(kit/'CANDIDATE.sha256')==proof['base_kit_sha256'],'wrong CPU kit')
    p=kit/'rtl/RenameBusyTable.sv';need(h(p)==proof['production_sha256']['RenameBusyTable'],'different production scoreboard');src=p.read_bytes().decode();alt=B['direct_reads'](B['derive'](src));need(B['h'](alt.encode())==proof['derived_table_sha256']['direct_reads'] and proof['proofs']['direct_reads']==dict(reset='proved',step='proved',collision_nonvacuous=True),'unqualified candidate')
    hdr=src.split('module RenameBusyTable(',1)[1].split(');',1)[0];defs=re.findall(r'^\s*(input|output)\s+(\[6:0\]\s+)?(\w+)\s*,?',hdr,re.M);base=0;fast={};links=[];readouts=[]
    for io,width,n in defs:
        if n=='clock':links.append('.clock(clk)');continue
        if io=='output':links.append(f'.{n}(busy[{len(readouts)}])');readouts.append(n);continue
        w=7 if width else 1;link=f'launch[{base}]' if w==1 else f'launch[{base+w-1}:{base}]';links.append(f'.{n}({link})')
        if n in {f'io_wb_{k}_{i}' for k in ('valids','pdsts') for i in B['FAST']}:
            for i in range(w):fast[base+i]=f'{n}[{i}]'
        base+=w
    need(base==169 and len(readouts)==8 and len(fast)==32,'wrong I/O boundary');wrapper='\n'.join(['module busy_boundary(input clk, input [168:0] d, output [7:0] result);','(* DONT_TOUCH="true" *) reg [168:0] launch;','(* DONT_TOUCH="true" *) reg [7:0] capture;', 'wire [7:0] busy;', 'always @(posedge clk) begin launch <= d; capture <= busy; end','assign result = capture;','RenameBusyTable dut('+', '.join(links)+');','endmodule',''])
    return {'stock.sv':src.encode(),'direct_reads.sv':alt.encode(),'boundary.v':wrapper.encode(),'fast-bits.txt':''.join(f'{v} {k}\n' for k,v in fast.items()).encode(),'clock.xdc':b'create_clock -name cpu -period 5.714 [get_ports clk]\n'},fast

def checkpoint(p,step):
    with ZipFile(p) as z:
        need(z.testzip() is None,'bad DCP archive');x=ET.fromstring(z.read('dcp.xml'))
        need([x.find(n).get('Name') for n in ('Top','Part','OutOfContext','BUILD_NUMBER')]==[TOP,PART,'1','5239630'],'wrong DCP design');fs={n.get('Type'):n.get('Name') for n in x.findall('File')};qs=json.loads(z.read(fs['JSON_RDA']))['Design QoR Summary'];need([t['Task Name'] for t in qs]==['synth_design','opt_design','place_design','route_design'][:step+2],'wrong implementation stage')
        xdc=z.read(fs['XDC']).decode();active=[r.strip() for r in xdc.splitlines() if r.strip() and not r.strip().startswith(('#','set_property SRC_FILE_INFO ','set_property src_info '))];need(len(active)==1 and re.fullmatch(r'create_clock -period 5\.714 -name cpu \[get_ports clk\]',active[0]),'different constraints')
    return h(p)

def stage(tool,kit,root,case,i,end):
    mode=STAGES[i];inputs=root/'inputs';files,_=sources(kit);need(all((inputs/k).read_bytes()==v for k,v in files.items()),'different prepared input');drv=h(DRIVER);src=root/STAGES[i-1]/case/DCPS[i-1] if i else None; sid='-' if src is None else checkpoint(src,i-1)
    if src is not None:
        earlier=json.loads((root/(STAGES[i-1]+'-'+case+'-driver')/'exit.json').read_bytes());need(earlier['output_sha256']==sid and earlier['complete'] and earlier['driver_sha256']==drv,'wrong stage handoff')
    base=root/mode/case;wd=root/(mode+'-'+case+'-driver');need(not wd.exists() and not base.exists(),'existing run')
    phys,commit=mem();need(phys>=6900 and commit>=15000 and time.time()+15<end,'withhold local stage for primary build/deadline')
    wd.mkdir();args=[str(tool),'-mode','batch','-log','vivado.log','-nojournal','-source',DRIVER.as_posix(),'-tclargs',inputs.as_posix(),base.as_posix(),case,mode,src.as_posix() if src else '-',sid]
    job=J['Job']();proc=None;reason=None;low=phys;start=time.monotonic();cap=5120;peak=0;support=tool.parent.parent/'scripts/rt/fpga_tcl/rtSynthParallelPrep.tcl';support_h=h(support)
    try:
        limits=J['Limits']();limits.basic.flags=0x2000|0x200;limits.job_memory=cap*1024**2
        if not job.k.SetInformationJobObject(job.handle,9,C.byref(limits),C.sizeof(limits)):raise C.WinError(C.get_last_error())
        with (wd/'console.txt').open('xb') as f:
            proc=subprocess.Popen([sys.executable,'-B',str(HERE/'run-build-until.py'),'--worker',time.strftime('%Y-%m-%dT%H:%M:%S+00:00',time.gmtime(end)),*args],stdin=subprocess.PIPE,stdout=f,stderr=subprocess.STDOUT,cwd=wd,creationflags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS)
            job.attach(proc);proc.stdin.write(b'GO\n');proc.stdin.close()
            while proc.poll() is None:
                stat=J['Limits']();query=job.k.QueryInformationJobObject;query.argtypes=[J['W'].HANDLE,C.c_int,J['W'].LPVOID,J['W'].DWORD,J['W'].LPVOID];query.restype=J['W'].BOOL
                if not query(job.handle,9,C.byref(stat),C.sizeof(stat),None):raise C.WinError(C.get_last_error())
                peak=max(peak,stat.peak_job_memory//1024**2);phys,commit=mem();low=min(low,phys)
                if time.time()>=end:reason='deadline'
                elif phys<3200 or commit<9000:reason='memory reserve'
                elif time.monotonic()-start>660:reason='stage timeout'
                if reason:break
                time.sleep(.4)
    finally:
        job.close()
        if proc is not None:
            if not proc.stdin.closed:proc.stdin.close()
            proc.wait(timeout=20)
    mark=f'BUSY_FINISHED {mode} {case}';ok=reason is None and proc.returncode==0 and all((wd/n).is_file() and (wd/n).read_text(errors='replace').splitlines().count(mark)==1 for n in ('console.txt','vivado.log')) and h(DRIVER)==drv
    status=dict(case=case,stage=mode,returncode=proc.returncode,guard=reason,min_free_MiB=low,cap_MiB=cap,sampled_peak_job_MiB=peak,tool_support_sha256=support_h,source_sha256=sid,driver_sha256=drv,complete=False)
    try:
        if ok:status.update(output_sha256=checkpoint(base/DCPS[i],i),complete=True)
    finally:put(wd/'exit.json',json.dumps(status)+'\n')
    need(status['complete'],'partial or invalid '+mode+'/'+case); print('LOCAL_BUSY_READY',mode,case,flush=True)

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('kit',type=Path);a.add_argument('root',type=Path);a.add_argument('vivado',type=Path);a.add_argument('deadline');a.add_argument('--continue-prepared',action='store_true');a.add_argument('--cases',nargs='+' ,choices=CASES,default=CASES);v=a.parse_args();kit=v.kit.resolve(strict=True);root=v.root.resolve();tool=v.vivado.resolve(strict=True);end=J['instant'](v.deadline);need(kit!=root and kit not in root.parents and root not in kit.parents and tool.name.lower()=='vivado.bat','wrong output/tool');files,_=sources(kit)
    if not v.continue_prepared:
        need(not root.exists(),'use a new run');root.mkdir();(root/'inputs').mkdir();[put(root/'inputs'/n,b) for n,b in files.items()]
    for i,mode in enumerate(STAGES):
        for case in v.cases:
            if v.continue_prepared and (root/(mode+'-'+case+'-driver')/'exit.json').is_file():
                r=json.loads((root/(mode+'-'+case+'-driver')/'exit.json').read_bytes());need(r['complete'] and r['driver_sha256']==h(DRIVER) and checkpoint(root/mode/case/DCPS[i],i)==r['output_sha256'],'cannot skip incomplete or modified stage');continue
            stage(tool,kit,root,case,i,end)

if __name__=='__main__':main()
