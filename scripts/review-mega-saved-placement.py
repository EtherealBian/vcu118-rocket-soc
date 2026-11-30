#!/usr/bin/env python3
"""Bind the placement-only timing sample to the saved recovery checkpoint and native reports."""
from argparse import ArgumentParser
from collections import Counter
import csv
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

TOP='VCU118FPGATestHarness';CLK='clk_out1_harnessSysPLL';PREFIX='chiptop0/system/tile_prci_domain/element_reset_domain_boom_tile/'

def one(p,s):
    ms=re.findall(p,s,re.M)
    if len(ms)!=1:raise ValueError('missing or ambiguous '+p)
    return ms[0]

def need(x,s):
    if not x:raise ValueError(s)

def h(path):
    v=sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1<<20),b''):v.update(b)
    return v.hexdigest()

def analyze(dcp,d,log):
    dcp=dcp.resolve(strict=True);d=d.resolve(strict=True);sig=h(dcp);need(sig=='3ab4ed3d31716a57b6a2356b2996b745378b81641d989df8145b6d618c62dd49','wrong placement')
    with ZipFile(dcp) as z:
        root=ET.fromstring(z.read('dcp.xml'));need([root.find(n).get('Name') for n in ('Top','Part','OutOfContext','BUILD_NUMBER')]==[TOP,'xcvu9p-flga2104-2L-e','0','5239630'],'wrong full chip');q=json.loads(z.read(TOP+'_rda.json'));need(q['Report Information']['Design State']=='Fully Placed' and [r['Task Name'] for r in q['Design QoR Summary']]==['synth_design','opt_design','place_design'],'wrong stage')
    trace=log.read_text(errors='replace'); finished='PLACED_REFERENCE_CAPTURED_NOT_ROUTED';need(trace.splitlines().count('PLACED_REFERENCE_SHA256='+sig)==trace.splitlines().count(finished)==1 and 'ERROR:' not in trace and one(r'^Command: open_checkpoint (.+)$',trace).lower()==dcp.as_posix().lower() and ('-tclargs capture '+dcp.as_posix()+' '+d.as_posix()).lower() in one(r'^# Command line\s+: (.+)$',trace).lower(),'different report source')
    detailed=(d/'cpu-detail.rpt').read_text(); summary=(d/'timing.rpt').read_text(); rt=(d/'route.rpt').read_text();tab=list(csv.DictReader((d/'cpu-setup.tsv').open(),delimiter='\t'))
    for text,leaf in [(detailed,'cpu-detail.rpt'),(summary,'timing.rpt')]:
        need(one(r'^\| Design State\s*:\s*(.+)$',text).strip()=='Fully Placed' and one(r'^\| Design\s*:\s*(.+)$',text).strip()==TOP and one(r'^\| Command\s*:\s*(.+)$',text).strip().lower().endswith('-file '+(d/leaf).as_posix().lower()),'report from another stage/path')
    need([int(row['rank']) for row in tab]==list(range(1,161)) and len({row['destination'] for row in tab})==160,'incomplete endpoint sample');slacks=[D(row['slack_ns']) for row in tab];need(slacks==sorted(slacks) and slacks[-1]<0,'unexpected rank')
    secs=re.split(r'(?m)(?=^Slack \()',detailed)[1:];need(len(secs)==12,'missing native detail')
    details=[]
    for x,s in zip(tab,secs):
        src=one(r'^  Source:\s+(\S+)',s);end=one(r'^  Destination:\s+(\S+)',s); slack=one(r'^Slack \(VIOLATED\)\s*:\s*(-[\d.]+)ns',s); levels=one(r'^  Logic Levels:\s+(\d+)',s);data,logic,wire=one(r'^  Data Path Delay:\s+([\d.]+)ns\s+\(logic ([\d.]+)ns .*?route ([\d.]+)ns',s)
        need((src,end,slack,levels,data)==(x['source'],x['destination'],x['slack_ns'],x['levels'],x['data_ns']) and one(r'^  Path Group:\s+(\S+)',s)==CLK and one(r'^  Requirement:\s+([\d.]+)ns',s)=='5.714' and '(fo=' in s and ', estimated)' in s and abs(D(data)-D(logic)-D(wire))<=D('.001'),'TSV and stage detail disagree')
        details.append(dict(rank=int(x['rank']),source=src[len(PREFIX):],capture=end[len(PREFIX):],slack_ns=slack,data_ns=data,logic_ns=logic,estimated_interconnect_ns=wire,levels=int(levels)))
    match=re.search(r'WNS\(ns\)\s+TNS\(ns\)\s+TNS Failing Endpoints[^\n]+\n[-\s]+\n\s*(-?[\d.]+)\s+(-?[\d.]+)\s+(\d+)\s+(\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(\d+)\s+(\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(\d+)\s+(\d+)',summary);need(match is not None and match[1]==tab[0]['slack_ns'],'different device timing summary')
    def nets(key):return int(one(r'^\s*# of '+key+r'\.+\s*:\s*(\d+)\s*:',rt))
    routable=nets('routable nets');gaps=nets('nets with explicit gaps');unrouted=nets('unrouted nets');need(routable==gaps+unrouted and unrouted>0,'not the pre-route state')
    need(all(x[k].startswith(PREFIX) for x in tab for k in ('source','destination')),'non-tile endpoint');src=Counter(r['source'][len(PREFIX):] for r in tab);grp=Counter('/'.join(r['destination'][len(PREFIX):].split('/')[:2]) for r in tab)
    return dict(scope='Recovery reference checkpoint before post-placement physopt. Entire-device setup/hold estimates and 160 worst CPU setup endpoints, NOT routed slack or scores for the new candidate.',checkpoint_sha256=sig,placed_rda_wns_ns=q['Design QoR Summary'][-1]['WNS(ns)'],reopened_whole_device=dict(setup_wns_ns=match[1],setup_tns_ns=match[2],setup_failing=int(match[3]),setup_total=int(match[4]),hold_whs_ns=match[5],hold_ths_ns=match[6],hold_failing=int(match[7]),hold_total=int(match[8]),pulse_wpws_ns=match[9],pulse_failing=int(match[11])),routable=routable,explicit_gaps=gaps,unrouted=unrouted,sampled_endpoints=len(tab),last_sample_ns=tab[-1]['slack_ns'],by_launch=dict(src.most_common()),by_destination_region=dict(grp.most_common()),by_destination_subtree=dict(Counter('/'.join(row['destination'][len(PREFIX):].split('/')[:3]) for row in tab).most_common()),first_12_checked=details,report_sha256={p:h(d/p) for p in ('cpu-detail.rpt','cpu-setup.tsv','route.rpt','timing.rpt')})

if __name__=='__main__':
    ap=ArgumentParser(description=__doc__)
    for n in ('dcp','reports','capturelog'):ap.add_argument(n,type=Path)
    a=ap.parse_args();print(json.dumps(analyze(a.dcp,a.reports,a.capturelog),indent=2))
