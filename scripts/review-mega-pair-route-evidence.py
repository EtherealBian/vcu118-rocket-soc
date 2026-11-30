#!/usr/bin/env python3
"""Triage same-DCP route/timing/CDC/constraint reports. Never grants bit or board permission."""
from argparse import ArgumentParser
from collections import Counter
from datetime import datetime
from decimal import Decimal as D
import json
from pathlib import Path
import re
import runpy
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent;R=runpy.run_path(str(HERE/'recover-mega-timing-pair.py'));need,h,TOP=R['need'],R['h'],R['TOP'];CLK='clk_out1_harnessSysPLL'
COMMANDS={'timing':'report_timing_summary -report_unconstrained','coverage':'check_timing -verbose','cdc':'report_cdc -details','drc':'report_drc','clocks':'report_clocks','interactions':'report_clock_interaction','skew':'report_bus_skew','pulse':'report_pulse_width','methodology':'report_methodology'}
NAMES=dict(route='route.rpt',timing='timing.rpt',coverage='coverage.rpt',cdc='cdc.rpt',drc='drc.rpt',clocks='clocks.rpt',interactions='interactions.rpt',skew='bus-skew.rpt',pulse='pulse-width.rpt',methodology='methodology.rpt')
OLD={**NAMES,'route':'route-status.rpt','timing':'full-timing.rpt','coverage':'check-timing.rpt','drc':'routed-drc.rpt','clocks':'routed-clocks.rpt','interactions':'clock-interaction.rpt'}

def one(p,s):
    m=re.findall(p,s,re.M);need(len(m)==1,'missing/ambiguous '+p[:60]);return m[0]
def portable(s):return str(s).replace('\\','/').casefold()
def header(text,n,p):
    line=lambda k:one(r'^\| '+k+r'\s*:\s*([^\n]+?)\s*$',text);need('Vivado v.2024.2 (win64) Build 5239630' in line('Tool Version') and line('Design')==TOP and line('Design State') in ('Routed','Fully Routed'),'not full-chip routed Vivado 2024.2: '+n);need(portable(line('Command'))==portable(COMMANDS[n]+' -file '+p.as_posix()),'report command or run-directory mismatch: '+n)

def coverage(s):
    counts={}
    for n,num in re.findall(r'^\d+\. checking (\w+) \((\d+)\)\s*$',s,re.M):need(n not in counts or counts[n]==int(num),'inconsistent coverage entries');counts[n]=int(num)
    need({'no_clock','unconstrained_internal_endpoints','no_input_delay','no_output_delay','partial_input_delay','partial_output_delay','generated_clocks','loops','multiple_clock'}<=set(counts),'incomplete constraint coverage');return counts

def timing(s):
    pat=r'WNS\(ns\)\s+TNS\(ns\)\s+TNS Failing Endpoints[^\n]+\n[-\s]+\n([ \t]*-?[\d.]+(?:[ \t]+-?[\d.]+){11})[ \t]*\n';global_row=one(pat,s);cpu_row=one(r'^\s*'+CLK+r'[ \t]+(-?[\d.]+(?:[ \t]+-?[\d.]+){11})[ \t]*$',s)
    def table(line):
        a=line.split();groups={}
        for i,n in ((0,'setup'),(4,'hold'),(8,'pulse_width')):
            slack,total,failed,ends=a[i:i+4];sl,neg=D(slack),D(total);fc,ec=int(failed),int(ends);need(sl.is_finite() and neg.is_finite() and 0<=fc<=ec and ec>0 and neg<=0,'invalid timing row');need((not fc and sl>=0 and neg==0) or (fc>0 and sl<=0 and neg<=sl),'inconsistent negative slack');groups[n]=dict(worst_ns=slack,total_negative_ns=total,failing=fc,endpoints=ec)
        return groups
    g,c=table(global_row),table(cpu_row);need(all(c[n]['endpoints']<=g[n]['endpoints'] and c[n]['failing']<=g[n]['failing'] for n in c),'wrong CPU/global pairing');return g,c

def drc(s,default=False):
    split=s.rsplit('\n2. REPORT DETAILS\n',1);need(len(split)==2,'incomplete rule deck');a,b=split;need('Design limits: <entire design considered>' in a and 'Max checks: <unlimited>' in a and not re.search(r'^\s*Checks:\s+',a,re.M) and (not default or one(r'^\s*Ruledeck:\s*(\S+)\s*$',a)=='default'),'limited or non-default rule deck');found=int(one(r'^\s*Checks found:\s*(\d+)\s*$',a));rows=re.findall(r'^\|\s*([A-Z0-9]+-\d+)\s*\|\s*([^|]+?)\s*\|[^|]+\|\s*(\d+)\s*\|\s*$',a,re.M);want={};
    for rule,sev,cnt in rows:need(rule not in want,'duplicate rule');want[rule]=(sev,int(cnt))
    details=re.findall(r'^([A-Z0-9]+-\d+)#(\d+)\s+([^\r\n]+?)\s*$',b,re.M);need(len(details)==len({(r,i) for r,i,_ in details})==found and Counter((r,v) for r,i,v in details)==Counter({(r,v):n for r,(v,n) in want.items()}),'rule count/severity/detail disagreement');return dict(sorted(Counter(v for _,_,v in details).items()))

def cdc(s):
    req=re.findall(r'^(CDC-\d+)\s+(\S+)\s+(\d+)\s+\S+',s,re.M);need(len(req)==len({r for r,_,_ in req}) and req,'missing/duplicate CDC summary');summary=Counter({(r,sev):int(n) for r,sev,n in req});actual=Counter();critical=[];groups=re.split(r'(?m)^Source Clock:\s*([^\n]+)\nDestination Clock:\s*([^\n]+)\n',s)
    need(len(groups)>1,'missing clock pairs');
    for src,dst,block in zip(groups[1::3],groups[2::3],groups[3::3]):
        rows=re.findall(r'^\s*(\d+)[ \t]+(CDC-\d+)[ \t]+(\S+)[ \t]+([^\n]+)$',block,re.M);need(len(rows)==len({i for i,_,_,_ in rows}),'duplicated CDC pair entry');
        for i,rule,sev,detail in rows:
            actual[rule,sev]+=1
            if sev.lower()=='critical':critical.append(dict(rule=rule,from_clock=src.strip(),to_clock=dst.strip(),source_pin=detail.split()[-2],destination_pin=detail.split()[-1]))
    need(actual==summary,'CDC summary and details disagree');return dict(rule_counts={k:{'severity':sev,'count':int(n)} for k,sev,n in req},critical_paths=critical)

def route(s):
    rows={k:int(n) for k,n in re.findall(r'^\s*# of ([a-z ]+?)\.+\s*:\s*(\d+)\s*:',s,re.M)};need({'logical nets','nets not needing routing','routable nets','nets with routing errors'}<=rows.keys(),'missing route totals');need(rows['logical nets']==rows['nets not needing routing']+rows['routable nets'] and rows['routable nets']>0,'bad routing totals');full=rows.get('fully routed nets',0);need(full<=rows['routable nets'],'bad completed net count');gaps={k:n for k,n in rows.items() if ('gap' in k or 'unrouted' in k or 'partially routed' in k) and n};return dict(routable=rows['routable nets'],fully_routed=full,reported_errors=rows['nets with routing errors'],gaps=gaps,all_routable_done=full==rows['routable nets'] and not gaps and rows['nets with routing errors']==0)

def bus_skew(s):
    head,details=s.rsplit('\n2. Bus Skew Report Per Constraint\n',1);rows=re.findall(r'(?:^|\s)(Fast|Slow)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s*$',head,re.M);parts=re.split(r'(?m)^Id:\s*(\d+)\s*$',details);need(rows and len(rows)==len(parts[1::2]) and list(map(int,parts[1::2]))==list(range(1,len(rows)+1)),'incomplete bus-skew constraints');slacks=[]
    for (_,req,actual,slack),part in zip(rows,parts[2::2]):
        label,value=one(r'^Slack \((MET|VIOLATED)\)\s*:\s*(-?[\d.]+)ns',part);need(abs(D(req)-D(actual)-D(slack))<=D('.002') and D(value)==D(slack) and (label=='VIOLATED')==(D(value)<0),'bus-skew detail or sign disagrees');slacks.append(D(value))
    return dict(reported_constraints=len(slacks),worst_slack_ns=format(min(slacks),'.3f'),violated=sum(x<0 for x in slacks))

def bridge_clocks(s):
    found={}
    for line in s.splitlines():
        fields=re.split(r'[ \t]{2,}',line.strip());
        if len(fields)>2 and set(fields[:2])=={CLK,'mmcm_clkout0'}:
            key='cpu_to_mig' if fields[0]==CLK else 'mig_to_cpu';need(key not in found,'ambiguous bridge clock direction');found[key]=fields[2:]
    need(set(found)=={'cpu_to_mig','mig_to_cpu'},'missing CPU/MIG relationship');return found

def summarize(paths):
    texts={k:p.read_text(errors='strict') for k,p in paths.items()};need(set(texts)==set(NAMES),'missing report inputs');
    for n in COMMANDS:header(texts[n],n,paths[n]);
    clk=one(r'^'+CLK+r'\s+([\d.]+)\s+\{0\.000 2\.857\}\s+\S+\s+\{[^}]+\}\s*$',texts['clocks']);need(D(clk)==D('5.714'),'wrong CPU period');g,c=timing(texts['timing']);cov=coverage(texts['coverage']);need(coverage(texts['timing'])==cov,'coverage/timing disagree');rr=route(texts['route']);cc=cdc(texts['cdc']);dr=drc(texts['drc'],True);method=drc(texts['methodology']);flags=[]
    if not rr['all_routable_done']:flags.append('routing incomplete')
    flags.extend(n+' violations' for n,t in g.items() if t['failing']);flags.extend('coverage: '+n for n,count in cov.items() if count);flags.extend(['critical CDC crossings'] if cc['critical_paths'] else []);flags.extend(['CDC warnings require review'] if any(v['severity']=='Warning' and v['count'] for v in cc['rule_counts'].values()) else []);skew=bus_skew(texts['skew']);bridge=bridge_clocks(texts['interactions']);flags+=['bus skew violations'] if skew['violated'] else [];flags+=['CPU/MIG clock-group exception requires review'] if any('Ignored' in f for f in bridge.values()) else [];flags.extend(['DRC '+n for n,v in dr.items() if v]);flags.extend(['methodology '+n for n,v in method.items() if v]);return dict(scope='Diagnostic summary; no bitstream or board authorization. A clear numeric summary still requires human review of exceptions, IO interfaces, CDC, DRC, methodology and clock interactions.',cpu_period_ns=clk,route=rr,global_timing=g,cpu_timing=c,coverage=cov,cdc=cc,reported_bus_skew=skew,cpu_mig_interaction_native_fields=bridge,drc=dr,methodology=method,numeric_or_review_flags=flags,board_clearance=False,report_sha256={n:h(p) for n,p in paths.items()})

def canonical(run,log,stage):
    obj=run/'obj';n={'pre-final':3,'final':4}[stage];pid,suffix=R['recorded'](run,log);latest,partial=R['accepted_stages'](obj,suffix);need(latest>=n and R['FILES'][n] not in partial,'requested stage incomplete');cp=R['verify'](run,obj/R['FILES'][n],n,pid);d=obj/('review-pre-final' if n==3 else 'review-final');marker=['PAIR_PRE_FINAL_REPORTS'] if n==3 else ['PAIR_FINAL_TIMING_FAILED_NO_BIT','PAIR_REPORTS_COLLECTED_REVIEW_REQUIRED_NO_BIT'];rows=suffix.splitlines();wrote="INFO: [Common 17-1381] The checkpoint '"+(obj/R['FILES'][n]).as_posix()+"' has been generated.";hits=[j for j,row in enumerate(rows) if row in marker];need(len(hits)==1 and rows.count(wrote)==1 and hits[0]>rows.index(wrote),'no completed report marker for this checkpoint');need(all((d/t).is_file() and (d/t).stat().st_size>0 for t in R['REPORTS']),'partial report set');result=summarize({k:d/v for k,v in NAMES.items()});result.update(input_checkpoint_sha256=cp['sha256'],physical_stage=stage,original_candidate_sha256=R['read'](R['DOC']/'perf-mega175-timing-pair.json')['candidate_sha256']);return result

def archived(dcp,reports):
    locked=R['read'](R['DOC']/'perf-mega175-routed-checkpoint.json');need(h(dcp)==locked['routed_before_physopt_dcp']['sha256'],'foreign reference DCP');log=(reports/'review.log').read_text(errors='replace');opened=one(r'^Command: open_checkpoint (.+)$',log).strip('{}');need(portable(opened)==portable(dcp.as_posix()) and portable(one(r'^# Current directory\s*:\s*(.+)$',log))==portable(reports) and log.splitlines().count('FOUR_WIDE_PRE_PHYSOPT_DIAGNOSTICS_COMPLETE_NOT_RELEASE')==1 and 'FOUR_WIDE_PRE_PHYSOPT_CHECKPOINT_OPEN' in log.splitlines() and 'INFO: [Common 17-206] Exiting Vivado at ' in log and not re.search(r'^ERROR:',log,re.M),'wrong reference capture');r=summarize({k:reports/n for k,n in OLD.items()});r.update(input_checkpoint_sha256=locked['routed_before_physopt_dcp']['sha256'],physical_stage='archived original route before postroute phys_opt, NOT the live four-file design');return r

if __name__=='__main__':
    p=ArgumentParser(description=__doc__);s=p.add_subparsers(dest='op',required=True);a=s.add_parser('archived');a.add_argument('dcp',type=Path);a.add_argument('reports',type=Path);a=s.add_parser('current');a.add_argument('run',type=Path);a.add_argument('log',type=Path);a.add_argument('stage',choices=['pre-final','final']);a=p.parse_args();res=archived(a.dcp.resolve(strict=True),a.reports.resolve(strict=True)) if a.op=='archived' else canonical(a.run.resolve(strict=True),a.log.resolve(strict=True),a.stage);print(json.dumps(res,indent=2))
