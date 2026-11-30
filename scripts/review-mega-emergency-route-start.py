#!/usr/bin/env python3
"""Publish only a minimal independently checkable primary-termination/diagnostic-start receipt."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy

HERE=Path(__file__).resolve().parent;R=runpy.run_path(str(HERE/'recover-mega-timing-pair.py'));need=R['need'];h=R['h']

def audit(run,driver,guard,out):
    p,src,i,pid=R['inspect'](run,driver,guard,admitted=True);t=R['read'](out/'admission.json');need((driver/R['CLAIM']).read_bytes()==(out/'admission.json').read_bytes() and i==0 and t['decision']=='route_diagnostic' and t['primary_state']=='corroborated_host_failure','wrong diagnostic claim')
    # Historical receipts must still be usable after the deadline, without
    # admitting any action then. Re-evaluate the Windows evidence at its own
    # verified terminal epoch, never feed that epoch to execute or policy.
    ev=R['read'](out/'admission.json')['corroborated_incident'];events=[json.loads(l) for l in (guard/'state.jsonl').read_text().splitlines()];wp=events[0]['worker_pid'];X=runpy.run_path(str(HERE/'review-mega-host-exhaustion.py'));why=X['query'](run,driver,guard,pid,R['alive'](pid),R['alive'](wp),X['unix'](events[-1]['utc'])+1);need(why==ev and why['native_exit_code'] is None,'different native incident');need(t['source']==R['verify'](run,src,i,pid) and t['omitted_original_before_route']==['phys_opt_design','power_opt_design'],'wrong originating checkpoint or recipe');txt=(driver/'full.log').read_text(errors='replace').split('\nPAIR_SAVED=placed_before_physopt.dcp\n')[1];phase11=re.search(r'(?ms)^Phase 11 Rewire\n(.*?)^Phase 11 Rewire \| Checksum: [0-9a-f]+$',txt);need(phase11 and 'Phase 12 Critical Cell Optimization' in txt[phase11.end():] and 'phys_opt_design completed successfully' not in txt[phase11.end():],'different physical stage');wns,tns=re.findall(r'^INFO: \[Physopt 32-619\] Estimated Timing Summary \| WNS=(-?[\d.]+) \| TNS=(-?[\d.]+) \|$',phase11[1],re.M)[-1];lg=(out/'driver/diagnostic.log').read_text(errors='replace').replace('\\','/');ls=lg.splitlines();mark='FOUR_FILE_DIAGNOSTIC_INPUT='+t['source']['sha256'];opening='Command: open_checkpoint '+src.as_posix();beg='Command: route_design -directive Explore';need(all(ls.count(k)==1 for k in (mark,opening,beg)) and ls.index(mark)<ls.index(opening)<ls.index(beg),'native diagnostic has not begun routing the verified input');stop=lg.index('\n'+beg+'\n')+len(beg)+2
    return dict(scope='Primary implementation stopped, distinct single diagnostic route from its verified placement started. No native exception stack, final timing, bit or board result.',candidate_sha256=R['read'](R['DOC']/'perf-mega175-timing-pair.json')['candidate_sha256'],verified_placement_sha256=t['source']['sha256'],source_stage=t['source_stage'],primary_ended_utc=events[-1]['utc'],guarded_tree_exit_hex=why['guarded_tree_exit_hex'],native_exit_code=None,windows_resource_event=2004,resource_event_utc=why['os_event_utc'],os_event_commit_headroom_MiB=why['free_commit_MiB'],os_event_original_native_commit_MiB=why['original_vivado_commit_MiB'],same_pid_zero_byte_dump=True,original_final_log_sha256=h(driver/'full.log'),last_complete_preroute_phase=11,in_memory_estimated_wns_ns=wns,in_memory_estimated_tns_ns=tns,last_entered_phase=12,diagnostic_omitted_original_before_route=t['omitted_original_before_route'],diagnostic_route_directive='Explore',diagnostic_native_start_text_sha256=sha256(lg[:stop].encode()).hexdigest(),diagnostic_driver_sha256=t['driver_sha256'],deadline=t['deadline'],max_diagnostic_job_GiB=40)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('run','driver','guard','new_run'):p.add_argument(n,type=Path)
    a=p.parse_args();print(json.dumps(audit(*(v.resolve(strict=True) for v in vars(a).values())),indent=2))
