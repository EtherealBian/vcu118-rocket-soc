#!/usr/bin/env python3
"""Audit a stopped, partially completed Vivado implementation. Never infer routed timing."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

TOP = 'VCU118FPGATestHarness'
OPT = '5df3cc63d45b8ac00810195f62badf0ab6571d653aa6a88b9e21a5a4f46914c1'


def need(test, reason):
    if not test:
        raise ValueError(reason)


def digest(p):
    with p.open('rb') as f:
        h = sha256()
        for piece in iter(lambda:f.read(1024*1024), b''):
            h.update(piece)
        return h.hexdigest()


def audit(obj, log, synth):
    obj = obj.resolve(strict=True); top = obj/'post_opt.dcp'
    expected = json.loads(synth.read_bytes())['whole_soc_synthesis_only']['candidate']
    need(digest(obj/'post_synth.dcp') == expected['checkpoint_sha256'] and digest(top) == OPT, 'wrong build or stage')
    with ZipFile(top) as z:
        meta = ET.fromstring(z.read('dcp.xml'))
        for k,v in [('Part','xcvu9p-flga2104-2L-e'),('Top',TOP),('OutOfContext','0'),('BUILD_NUMBER','5239630')]:
            need([e.get('Name') for e in meta.findall(k)] == [v], 'wrong checkpoint '+k)
        meta = json.loads(z.read(TOP+'_rda.json'))
        tasks = [(r['Task Name'],r['Directives']) for r in meta['Design QoR Summary']]
        need(meta['Report Information']['Design'] == TOP and meta['Report Information']['Design State'] == 'Synthesized' and tasks == [('synth_design',''),('opt_design','Explore')],'not the optimized unplaced netlist')
    data = log.read_bytes(); lines = data.decode(errors='replace').splitlines()
    def ix(s):
        need(lines.count(s)==1, 'missing or repeated milestone: '+s); return lines.index(s)
    stages=[x for x in lines if x.startswith('VCU118_STAGE=')]
    need(stages==['VCU118_STAGE='+s for s in ('prologue','init','synth','opt','place')], 'different stage history')
    i=ix('VCU118_STAGE=opt'); j=ix('VCU118_STAGE=place'); a=ix('Command: place_design -directive Explore'); b=ix('place_design completed successfully'); c=ix('Command: phys_opt_design -directive Explore'); e=ix('Phase 7 Critical Cell Optimization')
    need(i<ix("INFO: [Common 17-1381] The checkpoint '"+top.as_posix()+"' has been generated.")<j<a<b<c<e, 'incorrect lineage or order')
    summary=re.findall(r'^INFO: \[Place 30-746\] Post Placement Timing Summary WNS=(-?\d+\.\d+)\.', '\n'.join(lines[a:b]), re.M)
    need(len(summary)==1 and not any(x in ('phys_opt_design completed successfully','route_design completed successfully') for x in lines[c:]), 'not the interrupted optimization log')
    need(not any((obj/n).exists() for n in ('post_place.dcp','routed_before_physopt.dcp','post_route.dcp',TOP+'.bit')), 'stage has newer results; reassess')
    return dict(scope='Original recovery run only. Placement estimate before post-placement optimization; not routed timing, CDC signoff or hardware.',synth_sha256=expected['checkpoint_sha256'],opt_sha256=OPT,original_log_sha256=sha256(data).hexdigest(),opt_checkpoint_tasks=tasks,original_placement_wns_estimate_ns=summary[0],last_logged_physopt_phase='7 Critical Cell Optimization',post_place_checkpoint=False)


if __name__=='__main__':
    ap=ArgumentParser(description=__doc__)
    for k in ('obj','log','completed_synthesis_review'): ap.add_argument(k,type=Path)
    a=ap.parse_args(); print(json.dumps(audit(a.obj,a.log,a.completed_synthesis_review),indent=2))
