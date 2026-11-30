#!/usr/bin/env python3
"""Assess the first completed seven phases of the four-file pre-route physopt, not a new DCP."""
import argparse
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy

HERE=Path(__file__).resolve().parent;V=runpy.run_path(str(HERE/'recover-mega-timing-pair.py'));need=V['need'];P=('Physical Synthesis Initialization','SLR Crossing Optimization','Fanout Optimization','Single Cell Placement Optimization','Multi Cell Placement Optimization','Rewire','Critical Cell Optimization');PREFIX='chiptop0/system/tile_prci_domain/element_reset_domain_boom_tile/'

def one(rx,s):
    m=re.findall(rx,s,re.M);need(len(m)==1,'missing/ambiguous '+rx[:60]);return m[0]

def measure(text):
    shape=r'^Phase {i} {label}\n([\s\S]*?)^Phase {i} {label} \| Checksum: ([0-9a-f]+)\n\nTime \(s\): cpu = (\d+:\d+:\d+) ; elapsed = (\d+:\d+:\d+)';rows=[];pos=0;clock=lambda s:sum(int(n)*k for k,n in zip((3600,60,1),s.split(':')))
    for i,label in enumerate(P,1):
        matches=list(re.finditer(shape.format(i=i,label=label),text,re.M));need(len(matches)==1 and matches[0].start()>=pos,'incomplete or repeated '+label);m=matches[0];pos=m.end();body=m[1];pair=one(r'^INFO: \[Physopt 32-619\] Estimated Timing Summary \| WNS=(-?[\d.]+) \| TNS=(-?[\d.]+) \|$',body);wns,tns=map(D,pair);need(wns.is_finite() and tns.is_finite() and (tns<=wns<0 or wns>=0 and tns==0),'invalid phase estimate');secs=clock(m[4]);need(not rows or secs>=rows[-1]['elapsed_s'],'nonmonotonic session');row=dict(phase=i,name=label,checksum=m[2],elapsed_s=secs,approx_wns_ns=pair[0],approx_tns_ns=pair[1]);
        if rows:row.update(delta_wns_ns=format(wns-D(rows[-1]['approx_wns_ns']),'.3f'),delta_tns_ns=format(tns-D(rows[-1]['approx_tns_ns']),'.3f'))
        rows.append(row)
    n=int(one(r'^INFO: \[Physopt 32-46\] Identified (\d+) candidate nets for critical-cell optimization\.$',body));rep=re.findall(r'^INFO: \[Physopt 32-81\] Processed net (\S+)\. Replicated (\d+) times\.$',body,re.M);skip=re.findall(r'^INFO: \[Physopt 32-572\] Net (\S+) was not replicated\.$',body,re.M);replace=re.findall(r'^INFO: \[Physopt 32-601\] Processed net (\S+)\. Net driver (\S+) was replaced\.$',body,re.M);done,created=map(int,one(r'^INFO: \[Physopt 32-232\] Optimized (\d+) nets\. Created (\d+) new instances\.$',body));p2=tuple(map(int,one(r'^INFO: \[Physopt 32-775\] End 1 Pass\. Optimized (\d+) nets or cells\. Created (\d+) new cells, deleted (\d+) existing cell and moved (\d+) existing cell$',body)));names=[k for k,_ in rep+replace]+skip;need(len(set(names))==len(names)<=n and all(x.startswith(PREFIX) for x in names) and all(int(v)>0 for _,v in rep),'unaccounted or duplicate reported net');need(done==len(rep)+len(replace) and created==sum(int(v) for _,v in rep) and p2==(done,created,0,0),'native optimization counters disagree');
    return rows,dict(candidates=n,optimized=done,replicated_nets=len(rep),driver_replacements=len(replace),explicitly_not_replicated=len(skip),candidates_without_individual_outcome=n-len(names),created_instances=created,replicas_by_native_net={k[len(PREFIX):]:int(v) for k,v in rep})

def audit(run,log):
    pid,_=V['recorded'](run,log);d=V['dcp'](run/'obj'/V['FILES'][0],0,run,pid);raw=log.read_bytes();mark=b'PAIR_SAVED=placed_before_physopt.dcp';m=re.search(rb'(?m)^'+mark+rb'\r?\n',raw);need(m,'not started from the published four-file placement');end=re.search(rb'(?m)^Phase 7 Critical Cell Optimization \| Checksum: [0-9a-f]+\r?\n\r?\nTime \(s\): cpu = [^\r\n]+\r?\n',raw[m.end():]);need(end,'phase 7 not complete');stop=m.end()+end.end();chunk=raw[m.end():stop].decode(errors='strict').replace('\r\n','\n');actions=re.findall(r'^Command: (.+)$',chunk,re.M);need(actions==['phys_opt_design -directive Explore'],'unexpected native actions after placed checkpoint');rows,counts=measure(chunk);base=V['read'](V['DOC']/'perf-mega175-timing-placement.json')['candidate'];need(d['sha256']==base['checkpoint_sha256'],'wrong input');return dict(scope='Native pre-route estimates inside the first explicit Explore physopt; stable log prefix only, not a saved post-physopt design, routed slack or a board score.',candidate_kit_sha256=V['read'](V['DOC']/'perf-mega175-timing-pair.json')['candidate_sha256'],starting_placement_sha256=d['sha256'],log_prefix_bytes=stop,log_prefix_sha256=sha256(raw[:stop]).hexdigest(),phases=rows,first_through_seventh_delta_ns={k:format(D(rows[-1]['approx_'+k+'_ns'])-D(rows[0]['approx_'+k+'_ns']),'.3f') for k in ('wns','tns')},phase7=counts)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('run',type=Path);a.add_argument('log',type=Path);p=a.parse_args();print(json.dumps(audit(p.run.resolve(strict=True),p.log.resolve(strict=True)),indent=2))
