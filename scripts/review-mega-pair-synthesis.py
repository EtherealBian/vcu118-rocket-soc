#!/usr/bin/env python3
"""Compare actual full-device synthesis inputs/footprints and validate the optimized checkpoint (not STA)."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
from xml.etree import ElementTree as ET
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent;S=runpy.run_path(str(HERE/'review-mega-recovery-synthesis.py'));need=S['need'];digest=S['digest'];portable=S['portable'];TOP=S['TOP']

def doc(n):return json.loads((HERE.parent/'docs'/('perf-mega175-'+n+'.json')).read_bytes())

def observations(kit,run,log,tools):
    sums=S['SEALS'](kit);order=(kit/'sources.f').read_text().splitlines();need(len(order)==len(set(order))==549 and [portable(kit/k) for k in order]==[portable(k) for k in (run/'sources.windows.f').read_text().splitlines()],'unmatched source order');need(S['project_ip'](run,kit,order)==doc('timing-project')['project'],'different board project or generated IP')
    raw=log.read_bytes();end=S['BOUNDARY'].search(raw);need(end,'incomplete constraint application');piece=raw[:end.end()];head,stage=piece.decode(errors='replace').replace('\r\n','\n').split(S['STAGE']);before=stage.split('\nFinished RTL Elaboration :',1)[0];entries=[(kit/k,'kit/'+k) for k in sums];ip=run/'obj/ip';entries += [(p,'ip/'+p.relative_to(ip).as_posix()) for p in ip.rglob('*') if p.is_file()];entries += [(tools/S['LIB'],'tool/'+S['LIB'])];ids={portable(p):(label,p) for p,label in entries};paths=dict((n,p) for p,n in entries)
    mods=S['module_rows'](before,ids);xdc=S['constraints'](stage,ids);used={k:digest(paths[k]) for k in sorted({v[1] for v in mods}|{v[0] for v in xdc})};need(all(not k.startswith('kit/') or sums[k[4:]]==v for k,v in used.items()),'source or constraints drift');return sha256(piece).hexdigest(),head,mods,xdc,used,raw

def checkpoint(p,tasks):
    with ZipFile(p) as z:
        need(z.testzip() is None and len(z.namelist())==len(set(z.namelist())),'incomplete/corrupt DCP');x=ET.fromstring(z.read('dcp.xml'));need([x.find(n).get('Name') for n in ('Top','Part','OutOfContext','BUILD_NUMBER')]==[TOP,'xcvu9p-flga2104-2L-e','0','5239630'],'wrong device or stage scope');fs={e.get('Type'):e.get('Name') for e in x.findall('File')};r=json.loads(z.read(fs['JSON_RDA']));need(r['Report Information']['Design']==TOP and r['Report Information']['Design State']=='Synthesized' and [(t['Task Name'],t['Directives']) for t in r['Design QoR Summary']]==tasks,'wrong implementation stage')
    return digest(p)

def audit(base,oldrun,oldlog,kit,run,log,prep,tools):
    p=doc('timing-pair');ref=doc('synth-lineage');proj=doc('timing-project'); need((digest(base/'CANDIDATE.sha256'),digest(kit/'CANDIDATE.sha256'))==(p['base_sha256'],p['candidate_sha256']), 'mixed design pair');old=observations(base,oldrun,oldlog,tools);new=observations(kit,run,log,tools);need(old[0]==ref['candidate']['log_prefix_sha256'],'wrong reference log')
    driver=HERE/'implement-mega-timing-pair.tcl';need(digest(driver)==proj['driver_sha256'],'changed driver');cmd=re.findall(r'^# Command line\s+: (.+)$',new[1],re.M);need(len(cmd)==1 and portable(cmd[0])==portable('vivado.exe -mode batch -log full.log -nojournal -source '+str(driver)+' -tclargs full '+str(kit)+' '+str(run)+' '+str(prep)),'different full run');need(digest(prep/'project-state.tcldata')==proj['private_project_state_sha256'],'different prepared files')
    m=lambda rows:Counter((v[0],v[1],v[3]) for v in rows);need(m(old[2])==m(new[2]) and old[3]==new[3] and S['fingerprint'](old[3])==ref['candidate']['ordered_xdc_scopes_sha256'],'changed elaborated topology or XDC scopes');need(set(old[4])==set(new[4]) and {k[4:]:v for k,v in new[4].items() if old[4][k]!=v and k.startswith('kit/')}==p['changed'] and all(v==old[4][k] for k,v in new[4].items() if not k.startswith('kit/')),'observed inputs differ beyond four RTL edits')
    marker=re.search(rb'(?m)^VCU118_STAGE=place\r?\n',new[5]);need(marker,'no transition to placement');raw=new[5][:marker.end()];text=raw.decode(errors='replace').replace('\r\n','\n');syn=text.split(S['STAGE'])[1].split('\nVCU118_STAGE=opt\n')[0];obj=run/'obj';synth=obj/'post_synth.dcp';opt=obj/'post_opt.dcp';counts,table=S['SHARED']['completed_table'](syn,synth);required=['PAIR_FULL_ORDER_VERIFIED','Command: synth_design -top '+TOP+' -flatten_hierarchy rebuilt','synth_design completed successfully',"INFO: [Common 17-1381] The checkpoint '"+synth.as_posix()+"' has been generated.",'VCU118_STAGE=opt','Command: opt_design -directive Explore','opt_design completed successfully',"INFO: [Common 17-1381] The checkpoint '"+opt.as_posix()+"' has been generated.",'VCU118_STAGE=place'];lines=text.splitlines();need(all(lines.count(x)==1 for x in required) and [lines.index(x) for x in required]==sorted(lines.index(x) for x in required) and not re.search(r'^ERROR:',text,re.M),'incomplete synth/opt chain')
    before=ref['whole_soc_synthesis_only']['candidate'];synth_id=checkpoint(synth,[('synth_design','')]);o=checkpoint(opt,[('synth_design',''),('opt_design','Explore')]);mig=S['RESET'](synth);need(mig['checkpoint_sha256']==synth_id and mig['generated_xdc_sha256']==before['serialized_mig_sys_rst']['generated_xdc_sha256'],'different scoped reset XDC');total=sum(counts['LUT'+str(j)] for j in range(1,7));prev=before['primitive_counts'];delta={k:counts.get(k,0)-prev.get(k,0) for k in sorted(counts.keys()|prev.keys()) if counts.get(k,0)!=prev.get(k,0)}
    return dict(scope='Full four-file candidate at completed synthesis and opt_design; not placed or routed timing, signoff or a board score.',base_sha256=p['base_sha256'],candidate_sha256=p['candidate_sha256'],synthesis_dcp_sha256=synth_id,optimized_dcp_sha256=o,post_opt_log_prefix_sha256=sha256(raw).hexdigest(),cell_table_sha256=table,ordered_hdl=549,elaborations=len(new[2]),ordered_xdc_scopes=len(new[3]),xdc_scopes_sha256=S['fingerprint'](new[3]),changed_observed_inputs=p['changed'],same_observed_files=len(new[4])-len(p['changed']),synthesized_mig_exception=mig,sum_lut1_to_lut6=total,lut_primitive_delta=total-before['sum_LUT1_to_LUT6'],primitive_counts=counts,primitive_delta=delta)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for k in 'base oldrun oldlog kit run log prepared vivado'.split():a.add_argument(k,type=Path)
    p=a.parse_args();print(json.dumps(audit(*(x.resolve(strict=True) for x in vars(p).values())),indent=2))
