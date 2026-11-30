#!/usr/bin/env python3
"""Audit the paired scoreboard cut's real stage chain; distinguish pre-place from routed data."""
import argparse
import csv
from decimal import Decimal as D
import json
from pathlib import Path
import re
import runpy

HERE=Path(__file__).resolve().parent;B=runpy.run_path(str(HERE/'run-mega-busy-boundary.py'));M=runpy.run_path(str(HERE/'review-mega-mshr-ooc.py')); need=B['need'];h=B['h'];one=M['single'];stamp=M['stamp']

def native(p,begin,end,state):
    s=p.read_text(errors='strict');need(one(r'^\| Design\s*:\s*(\S+)\s*$',s)=='busy_boundary' and one(r'^\| Design State\s*:\s*([^\n]+?)\s*$',s)==state and 'Vivado v.2024.2 (win64) Build 5239630' in s,'wrong report design/state');need(begin<=stamp(one(r'^\| Date\s*:\s*(.+)$',s).strip())<=end,'report from another session');return s

def inspect_stage(root,case,i,source,source_sha,previous=None):
    mode=B['STAGES'][i];d=root/mode/case;wd=root/(mode+'-'+case+'-driver');log=(wd/'vivado.log').read_text(errors='replace').replace('\\','/');ls=log.splitlines();dst=d/B['DCPS'][i];rec=json.loads((wd/'exit.json').read_bytes());sha=B['checkpoint'](dst,i)
    need(rec['complete'] and rec['returncode']==0 and rec['guard'] is None and rec['case']==case and rec['stage']==mode and rec['driver_sha256']==h(B['DRIVER']) and sha==rec['output_sha256'] and rec['source_sha256']==source_sha,'stage receipt mismatch')
    display=source.as_posix() if source else '-'; cli='vivado.exe -mode batch -log vivado.log -nojournal -source '+B['DRIVER'].as_posix()+' -tclargs '+' '.join([(root/'inputs').as_posix(),d.as_posix(),case,mode,display,source_sha]);need(one(r'^# Command line\s+: (.*)$',log)==cli and one(r'^# Current directory\s+: (.*)$',log)==wd.as_posix(),'different stage source or session')
    cmds=[line for line in ls if re.match(r'^Command: (?:synth_design|opt_design|open_checkpoint|place_design|route_design|phys_opt_design)(?: |$)',line)]
    expected=([f'Command: synth_design -top busy_boundary -part {B["PART"]} -mode out_of_context -flatten_hierarchy rebuilt','Command: opt_design'] if i==0 else ['Command: open_checkpoint '+display,'Command: '+mode+'_design']);need(cmds==expected,'wrong operation sequence')
    if not i:
        for module,file in [('busy_boundary','boundary.v'),('RenameBusyTable',case+'.sv')]:
            path=(root/'inputs'/file).as_posix(); a=re.findall(r"^INFO: \[Synth 8-6157\] synthesizing module '"+module+r"' \[(.+):(\d+)\]$",log,re.M);b=re.findall(r"^INFO: \[Synth 8-6155\] done synthesizing module '"+module+r"' (?:\([^()]+\) )?\[(.+):(\d+)\]$",log,re.M)
            need(len(a)==1 and a==b and a[0][0]==path,'unmatched elaborated RTL')
        xdc=(root/'inputs/clock.xdc').as_posix();need('Parsing XDC File ['+xdc+']' in ls and 'Finished Parsing XDC File ['+xdc+']' in ls,'unmatched input constraints')
    seq=([f'BUSY_SOURCE {mode} {case} {source_sha}'] if i else [])+expected+["INFO: [Common 17-1381] The checkpoint '"+dst.as_posix()+"' has been generated.",f'BUSY_FINISHED {mode} {case}'];need(not re.search(r'^ERROR:',log,re.M) and all(ls.count(x)==1 for x in seq) and [ls.index(x) for x in seq]==sorted(ls.index(x) for x in seq),'incomplete stage')
    start=stamp(one(r'^# Start of session at:\s+(.+)$',log));end=stamp(one(r'^INFO: \[Common 17-206\] Exiting Vivado at (.+)\.\.\.$',log));need(start<=end and (not previous or previous<=start),'wrong stage ordering')
    with B['ZipFile'](dst) as z:
        meta=B['ET'].fromstring(z.read('dcp.xml')); fs={v.get('Type'):v.get('Name') for v in meta.findall('File')}
        required=['EDIF','JSON_RDA','XDC']+(['PHYSDB_PLACE'] if i>=1 else [])+(['PHYSDB_ROUTE'] if i==2 else [])
        need(len(z.namelist())==len(set(z.namelist())) and all(k in fs and z.getinfo(fs[k]).file_size>0 for k in required),'missing native design database')
        need(start<=stamp(json.loads(z.read(fs['JSON_RDA']))['Report Information']['Date'])<=end,'DCP belongs to another session')
    if i==2:
        finish=one(r'^Phase 8 Route finalize\n([\s\S]+?)^Phase 8 Route finalize \| Checksum: [a-f0-9]+$',log)
        for metric in ('Failed Nets','Unrouted Nets','Partially Routed Nets','Node Overlaps'):need(one(r'^  Number of '+metric+r'\s*= (\d+)$',finish)=='0','route unfinished')
    return dict(stage=mode,checkpoint_sha256=sha,source_checkpoint_sha256=source_sha,log_sha256=h(wd/'vivado.log')),dst,start,end

def timing_scope(d,fast,start,end,routed):
    state='Routed' if routed else 'Optimized';f=d/'paths.tsv';rows=list(csv.DictReader(f.open(),delimiter='\t'));wanted={('fast',str(b),'max') for b in fast}|{('fast_worst','all','max')}|{('feedback','all',kind) for kind in ('max','min')}|{(g,str(i),k) for g in ('read','anyread') for i in range(8) for k in ('max','min')};need(len(rows)==len(wanted) and {(r['group'],r['bit'],r['kind']) for r in rows}==wanted,'missing or duplicated endpoint query'); detail=[]; data={}
    def interior(pin):return not re.match(r'^(launch|capture)_reg\[',pin)
    for r in rows:
        g,b,k=r['group'],r['bit'],r['kind'];s,t=r['from'],r['to'];need(int(r['levels'])>=0 and D(r['data_ns'])>=0,'invalid path')
        if g=='fast':need(re.fullmatch(r'launch_reg\['+b+r'\]/[CQ]',s) and interior(t),'wrong fast input bit')
        elif g=='fast_worst':
            ma=re.fullmatch(r'launch_reg\[(\d+)\]/[CQ]',s);need(ma and int(ma[1]) in fast and interior(t),'wrong worst launch')
        elif g=='feedback':need(interior(s) and interior(t),'not interior feedback')
        else:need(t==f'capture_reg[{b}]/D' and (g=='anyread' or interior(s)),'wrong read endpoint')
        if g in ('fast_worst','feedback','read'):
            p=d/f'detail-{g}-{b}-{k}.rpt';text=native(p,start,end,state);cmd=one(r'^\| Command\s*:\s*(.+)$',text).strip();need(cmd.startswith('report_timing -of_objects [get_timing_paths ') and cmd.endswith(' -input_pins -file '+p.name) and '-delay_type '+k+' -max_paths 1 -nworst 1' in cmd,'different STA request')
            need(re.findall(r'^  (?:Source|Destination):\s+(\S+)\n[^\n]+clocked by cpu  \{rise@0.000ns fall@2.857ns period=5.714ns\}',text,re.M)==[s,t] and one(r'^  Path Group:\s+(\S+)',text)=='cpu' and one(r'^  Path Type:\s+(\w+)',text)==('Setup' if k=='max' else 'Hold'),'path and endpoint mismatch')
            slack=one(r'^Slack \((?:MET|VIOLATED)\)\s*:\s*(-?[\d.]+)ns',text);delay=one(r'^  Data Path Delay:\s+([\d.]+)ns',text);level=one(r'^  Logic Levels:\s+(\d+)',text);need((D(slack),D(delay),int(level))==(D(r['slack_ns']),D(r['data_ns']),int(r['levels'])),'path report and TSV disagree')
            if routed:
                nets=re.findall(r'net \(fo=\d+, ([^)]+)\)[^\n]*?\s+(\S+)\s*$',text,re.M);need(len(nets)>=3 and len(re.findall(r'\bclk \(IN\)\s*$',text,re.M))==2 and nets[0]==('unset','dut/clk' if s.startswith('dut/') else 'clk') and nets[-1]==('unset','dut/clk' if t.startswith('dut/') else 'clk') and all(kind=='routed' for kind,_ in nets[1:-1]),'unrouted data net or different clock model')
            detail.append(p.name)
        data[g,b,k]=r
    tm=native(d/'timing.rpt',start,end,state);util=native(d/'utilization.rpt',start,end,state).split('1.1 Summary of Registers by Type\n---',1)[0]
    summary=re.search(r'WNS\(ns\)\s+TNS\(ns\)\s+TNS Failing Endpoints[^\n]+\n[-\s]+\n\s*(-?[\d.]+)\s+(-?[\d.]+)\s+(\d+)\s+(\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(\d+)',tm);need(summary,'missing STA summary');x=dict(state=state,clb_luts=int(one(r'^\| CLB LUTs\*?\s*\|\s*(\d+)\s*\|.*$',util)),clb_registers=int(one(r'^\| CLB Registers\s*\|\s*(\d+)\s*\|.*$',util)),checked_native_details=len(detail),checked_table_queries=len(rows),hashes={n:h(d/n) for n in ('paths.tsv','timing.rpt','utilization.rpt',*sorted(detail))})
    coverage={}
    for check,n in [('no_clock',0),('unconstrained_internal_endpoints',0),('no_input_delay',169),('no_output_delay',8)]:
        need(set(re.findall(r'^\d+\. checking '+check+r' \((\d+)\)\s*$',tm,re.M))=={str(n)},'unexpected register or I/O constraint coverage');coverage[check]=n
    x['coverage']=coverage
    def measures(r):return dict(slack_ns=r['slack_ns'],data_ns=r['data_ns'],levels=int(r['levels']),launch=r['from'],capture=r['to'])
    def worst(rs,kind):return min(rs,key=lambda r:D(r['slack_ns']))
    singles=[v for (g,b,k),v in data.items() if g=='fast'];need(D(data['fast_worst','all','max']['slack_ns'])==min(D(r['slack_ns']) for r in singles),'group and individual launch timing disagree');x['fast_data_by_input']={fast[int(r['bit'])]:measures(r) for r in singles};x['worst']={}
    x['worst']['fast_to_state']=measures(data['fast_worst','all','max'])
    for k in ('max','min'):
        x['worst']['feedback_'+k]=measures(data['feedback','all',k]);x['worst']['state_to_read_'+k]=measures(worst([data['read',str(b),k] for b in range(8)],k));x['worst']['all_to_read_'+k]=measures(worst([data['anyread',str(b),k] for b in range(8)],k))
    x['whole_cut']=dict(setup_wns_ns=summary[1],setup_tns_ns=summary[2],setup_failing=int(summary[3]),hold_whs_ns=summary[5],hold_ths_ns=summary[6],hold_failing=int(summary[7]))
    for kind,slack in [('Setup',summary[1]),('Hold',summary[5])]:
        secs=[z for z in re.split(r'(?m)(?=^Slack \()',tm)[1:] if re.search('^  Path Type:\\s+'+kind+r'\b',z,re.M) and re.search(r'^  Path Group:\s+cpu\s*$',z,re.M)]
        rep=[z for z in secs if one(r'^Slack \((?:MET|VIOLATED)\)\s*:\s*(-?[\d.]+)ns',z)==slack];need(len(rep)==1,'ambiguous or missing global worst actual-clock path');z=re.split(r'(?m)^    Location\s+Delay type',rep[0],maxsplit=1)[0];x['whole_cut'][kind.lower()+'_path']=dict(launch=one(r'^  Source:\s+(\S+)',z),capture=one(r'^  Destination:\s+(\S+)',z),data_ns=one(r'^  Data Path Delay:\s+([\d.]+)ns',z),levels=int(one(r'^  Logic Levels:\s+(\d+)',z)))
    if routed:
        rt=(d/'route.rpt').read_text();ns=[int(one(r'^\s*# of '+g+r'\.+\s*:\s*(\d+)\s*:',rt)) for g in ('routable nets','fully routed nets','nets with routing errors')];need(ns[0]==ns[1] and ns[1]>0 and ns[2]==0,'incomplete fabric routing');x['fully_routed_nets']=ns[0];x['hashes']['route.rpt']=h(d/'route.rpt')
    return x

def audit(kit,root,routed,candidate_root=None):
    files,fast=B['sources'](kit);reports={};roots={'stock':root,'direct_reads':candidate_root or root}
    for case in B['CASES']:
        root=roots[case];need({p.name:p.read_bytes() for p in (root/'inputs').iterdir()}==files,'foreign physical inputs');chain=[];src=None;sid='-';prev=None
        for i in range(3 if routed else 1):
            r,src,start,prev=inspect_stage(root,case,i,src,sid,prev);sid=r['checkpoint_sha256'];chain.append(r)
        reports[case]=dict(chain=chain,metrics=timing_scope(src.parent,fast,start,prev,routed))
    ports={}
    for name,hi,lo in re.findall(r'\.(\w+)\(launch\[(\d+)(?::(\d+))?\]\)',files['boundary.v'].decode()):
        for bit in range(int(lo or hi),int(hi)+1):need(bit not in ports,'overlapping launch pins');ports[bit]=f'{name}[{bit-int(lo or hi)}]'
    need(set(ports)==set(range(169)),'incomplete launch map')
    for c in reports.values():
        for typ in ('setup_path','hold_path'):
            p=c['metrics']['whole_cut'][typ];m=re.fullmatch(r'launch_reg\[(\d+)\]/[CQ]',p['launch']);p['source_port_bit']=ports[int(m[1])] if m else None
    def delta(a,b,key):return format(D(b[key])-D(a[key]),'.3f')
    a,b=[reports[n]['metrics'] for n in B['CASES']]; diff={}
    for name,u in a['worst'].items():
        v=b['worst'][name]; diff[name]=dict(candidate_minus_stock_slack_ns=delta(u,v,'slack_ns'),candidate_minus_stock_data_ns=delta(u,v,'data_ns'),candidate_minus_stock_levels=v['levels']-u['levels'])
    dv=a['fast_data_by_input'];dr=b['fast_data_by_input'];need(set(dv)==set(dr),'mixed launch ports'); per={name:delta(dv[name],dr[name],'slack_ns') for name in dv}; better=sum(D(v)>0 for v in per.values());worse=sum(D(v)<0 for v in per.values()); comparison=dict(candidate_minus_stock=diff,fast_launch_slack_delta_ns=per,fast_launches_better=better,fast_launches_worse=worse,fast_launches_equal=len(per)-better-worse,clb_lut_delta=b['clb_luts']-a['clb_luts'],clb_register_delta=b['clb_registers']-a['clb_registers'],whole_cut_setup_slack_delta_ns=delta(a['whole_cut'],b['whole_cut'],'setup_wns_ns'))
    comparison['late_input_classes']={}
    for kind,num in [('valids',4),('pdsts',28)]:
        keys=[n for n in per if n.startswith('io_wb_'+kind+'_')];need(len(keys)==num,'wrong late input class'); ref=min(keys,key=lambda n:D(dv[n]['slack_ns']));alt=min(keys,key=lambda n:D(dr[n]['slack_ns']))
        comparison['late_input_classes'][kind]=dict(stock_worst_input=ref,candidate_worst_input=alt,stock_data_ns=dv[ref]['data_ns'],candidate_data_ns=dr[alt]['data_ns'],slack_delta_ns=delta(dv[ref],dr[alt],'slack_ns'),per_input_better=sum(D(per[n])>0 for n in keys),per_input_worse=sum(D(per[n])<0 for n in keys))
    return dict(scope=('One matched local place/route' if routed else 'Only optimized unplaced OOC timing estimates')+' for the scoreboard at 5.714 ns. Fabric boundaries; neither whole-chip slack nor throughput. HD.CLK_SRC not specified.',case_order=list(B['CASES']),driver_sha256=h(B['DRIVER']),inputs_sha256={k:B['sha256'](v).hexdigest() for k,v in files.items()},fast_launches=32,input_registers=169,read_registers=8,cases=reports,comparison=comparison)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('kit',type=Path);p.add_argument('runs',type=Path);p.add_argument('--optimized-only',action='store_true');p.add_argument('--candidate-root',type=Path);a=p.parse_args();print(json.dumps(audit(a.kit.resolve(strict=True),a.runs.resolve(strict=True),not a.optimized_only,a.candidate_root.resolve(strict=True) if a.candidate_root else None),indent=2))
