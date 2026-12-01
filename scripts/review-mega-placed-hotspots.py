#!/usr/bin/env python3
"""Tie saved path samples to both placed checkpoints. No routed timing or board claims."""
import argparse
from collections import Counter
import csv
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent; DOC=HERE.parent/'docs'
OLD=runpy.run_path(str(HERE/'review-mega-saved-placement.py')); H=runpy.run_path(str(HERE/'review-mega-data-hops.py'))
G=runpy.run_path(str(HERE/'review-mega-pair-route-evidence.py')); need,one=OLD['need'],OLD['one']; PREFIX=OLD['PREFIX']; CLK=OLD['CLK']; TOP=OLD['TOP']; DRIVER=HERE/'diagnose-mega-placed-route.tcl'
def doc(n):return json.loads((DOC/n).read_bytes())
def h(p):
    with p.open('rb') as f:return __import__('hashlib').file_digest(f,'sha256').hexdigest()
def clean(s):return s.removeprefix(PREFIX)
def capture(src,root):
    d=root/'capture';native=root/'capture-driver/vivado.log';ref=doc('perf-mega175-timing-placement.json')['candidate'];sig=h(src);need(sig==ref['checkpoint_sha256'],'different candidate placement')
    rec=[json.loads(l) for l in (root/'status.jsonl').read_text().splitlines()];need(rec[0]['input_sha256']==sig and rec[0]['driver_sha256']==h(DRIVER),'different session');valid=[r for r in rec if r['event']=='stage_finished' and r['stage']=='capture'];need(len(valid)==1 and valid[0]['log_sha256']==h(native),'missing capture receipt');hashes={k:h(d/k) for k in ('cpu-setup.tsv','cpu-detail.rpt','timing.rpt','route.rpt')};need(hashes==valid[0]['reports'],'report changed');log=native.read_text(errors='replace');lines=log.splitlines();cmd=one(r'^# Command line\s+: (.+)$',log).strip().replace('\\','/');need((' -source '+DRIVER.as_posix()+' -tclargs capture '+src.as_posix()+' '+d.as_posix()+' ').casefold() in cmd.casefold(),'wrong native inputs or output');require=['PAIR_RESTART_INPUT capture '+sig,'Command: open_checkpoint '+src.as_posix(),'PAIR_RESTART_REPORTS_WRITTEN capture'];need(all(lines.count(x)==1 for x in require) and [lines.index(x) for x in require]==sorted(lines.index(x) for x in require) and not re.search(r'^(ERROR:|Command: (?:place_design|route_design|phys_opt_design))',log,re.M),'not a read-only capture');g=json.loads((native.parent/'guard/state.jsonl').read_text().splitlines()[-1]);need(g['status']=='finished' and g['exit_code']==0,'capture did not exit cleanly')
    return hashes

def rows(p):
    with p.open(newline='') as f:data=list(csv.DictReader(f,delimiter='\t'))
    need(len(data)==len({x['destination'] for x in data})==160 and [int(r['rank']) for r in data]==list(range(1,161)) and [D(r['slack_ns']) for r in data]==sorted(D(r['slack_ns']) for r in data),'bad endpoint ranking');return data

def details(d,tab):
    raw=(d/'cpu-detail.rpt').read_text();cmd=one(r'^\| Command\s*:\s*(.+)$',raw).strip();need(cmd.endswith(' -file '+(d/'cpu-detail.rpt').as_posix()) and ' -delay_type max -max_paths 12 -nworst 1 -input_pins' in cmd and one(r'^\| Design State\s*:\s*(.+)$',raw).strip()=='Fully Placed','not placement report');sec=re.split(r'(?m)(?=^Slack \((?:MET|VIOLATED)\))',raw)[1:];need(len(sec)==12,'short sample');out=[]
    for r,s in zip(tab,sec):
        launch=one(r'^  Source:\s+(\S+)',s);cap=one(r'^  Destination:\s+(\S+)',s);slack=one(r'^Slack \((?:MET|VIOLATED)\)\s*:\s*(-?[\d.]+)ns',s);lev=int(one(r'^  Logic Levels:\s+(\d+)',s));dat,logic,route=one(r'^  Data Path Delay:\s+([\d.]+)ns\s+\(logic ([\d.]+)ns .*?route ([\d.]+)ns',s);need((r['source'],r['destination'],r['slack_ns'],int(r['levels']),r['data_ns'])==(launch,cap,slack,lev,dat) and one(r'^  Path Group:\s+(\S+)',s)==CLK and one(r'^  Requirement:\s+([\d.]+)ns',s)=='5.714','native row mismatch');hs=H['decompose'](s,dict(launch=launch,capture=cap,logic_levels=lev,logic_ns=logic,routing_ns=route,data_ns=dat),placed=True);longest=sorted(hs,key=lambda x:-D(x['increment_ns']))[:3];out.append(dict(rank=int(r['rank']),launch=clean(launch),capture=clean(cap),slack_ns=slack,data_ns=dat,logic_ns=logic,interconnect_ns=route,logic_levels=lev,interconnect_percent=str((100*D(route)/D(dat)).quantize(D('.1'))),crossings=sum(len(x['slr_crossings']) for x in hs),hop_status=dict(Counter(x['net_status'] for x in hs)),largest_data_hops=[dict(driver=clean(x['driver']),sink=clean(x['sink']),net=clean(x['net']),fanout=x['fanout'],delay_ns=x['increment_ns'],crossing=x['slr_crossings'],status=x['net_status']) for x in longest]))
    return out

def audit(src,root,base):
    hashes=capture(src,root);d=root/'capture';ref=doc('perf-mega175-saved-placement.json');need(all(h(base/k)==v for k,v in ref['report_sha256'].items()),'wrong reference measurement');a,b=rows(base/'cpu-setup.tsv'),rows(d/'cpu-setup.tsv');dt=details(d,b);old=details(base,a);need(old[0]['slack_ns']==ref['first_12_checked'][0]['slack_ns'],'wrong detailed comparison');st=(d/'timing.rpt').read_text();need(one(r'^\| Design State\s*:\s*(.+)$',st).strip()=='Fully Placed' and one(r'^\| Command\s*:\s*(.+)$',st).strip().endswith(' -file '+(d/'timing.rpt').as_posix()),'not this placement STA session');whole,cpu=G['timing'](st);need(cpu['setup']['worst_ns']==b[0]['slack_ns'],'CPU WNS and detailed ranking disagree');rt=G['route']((d/'route.rpt').read_text());need(not rt['all_routable_done'],'not pre-route');aa={v['destination']:v for v in a};bb={v['destination']:v for v in b};common=set(aa)&set(bb);same=sorted(x for x in common if aa[x]['source']==bb[x]['source']);sub=lambda v: '/'.join(clean(v).split('/')[:3]);return dict(scope='Full-device four-file placed checkpoint, read-only before explicit physopt; estimates only. Equal sample size/clock as reference; names are mapped netlist identities, not guaranteed RTL equivalence.',candidate_checkpoint_sha256=doc('perf-mega175-timing-placement.json')['candidate']['checkpoint_sha256'],reference_checkpoint_sha256=ref['checkpoint_sha256'],reports_sha256=hashes,whole_device=whole,cpu=cpu,route_state=rt,reference_worst=old[0],candidate_details=dt,top160=dict(worst=b[0]['slack_ns'],last=b[-1]['slack_ns'],launches=dict(Counter(clean(x['source']) for x in b).most_common()),capture_subtrees=dict(Counter(sub(x['destination']) for x in b).most_common()),same_named_endpoints=len(common),same_named_launch_and_end=len(same),matched_slack_delta_ns={clean(k):str(D(bb[k]['slack_ns'])-D(aa[k]['slack_ns'])) for k in same}))

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ('dcp','run','reference_capture'):ap.add_argument(n,type=Path)
    a=ap.parse_args();print(json.dumps(audit(*(v.resolve(strict=True) for v in vars(a).values())),indent=2))
