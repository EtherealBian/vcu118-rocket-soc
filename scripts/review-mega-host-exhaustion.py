"""Narrow independent evidence for one abrupt guard exit on the original Windows host.

No signal, recovery action, setting change, WER upload or arbitrary event-file input.
"""
from datetime import datetime,timezone,timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree as E

ES='{http://schemas.microsoft.com/win/2004/08/events/event}'; RS='{http://www.microsoft.com/Windows/Resource/Exhaustion/Detector/Events}'
PROVIDER='Microsoft-Windows-Resource-Exhaustion-Detector'
PINS={'native':'8ee3e12f484b34763d05d9cf08f01275e3d73427abf1c4f44a7c9ef5c6ed37cf','worker':'7cc3f1e061aacd4918cf04e7e490a8b11df783400ef0d39e41e234eb4b5ea2d2','guard':'23f0f4248a8e0580511139e33f1a5a28dc03600534a1679bf138545fec06690f'}

def need(ok,why):
    if not ok:raise ValueError(why)

def unix(s):return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()

def event_record(root,pid,start,finish):
    es,rs=ES,RS
    host=root.find(es+'System');need(host is not None and host.find(es+'Provider').get('Name')==PROVIDER and host.findtext(es+'EventID')=='2004' and host.findtext(es+'Channel')=='System','wrong Windows provider, channel or ID')
    t=unix(host.find(es+'TimeCreated').get('SystemTime'));need(0<=finish-t<=120,'exhaustion outside incident window')
    info=root.find(es+'UserData/'+rs+'MemoryExhaustionInfo');need(info is not None,'missing native memory data');system=info.find(rs+'SystemInfo');limit=int(system.findtext(rs+'SystemCommitLimit'));charge=int(system.findtext(rs+'SystemCommitCharge'));need(0<=limit-charge<=512*1024**2,'system was not near commit exhaustion')
    candidates=[p for p in info.find(rs+'ProcessInfo') if p.findtext(rs+'ID')==str(pid) and p.findtext(rs+'Name')=='vivado.exe'];need(len(candidates)==1,'native process not identified in OS event');pp=candidates[0];created=unix(pp.findtext(rs+'CreationTime'));need(0<=created-start<=5 and created<t,'not the original process start');private=int(pp.findtext(rs+'CommitCharge'));need(8*1024**3<private<=charge,'invalid Vivado commit counters')
    return dict(os_provider=PROVIDER,event=2004,record_id=int(host.findtext(es+'EventRecordID')),os_event_utc=datetime.fromtimestamp(t,timezone.utc).isoformat(),host_commit_limit_bytes=limit,host_commit_charge_bytes=charge,free_commit_MiB=round((limit-charge)/1024**2,3),original_vivado_commit_MiB=round(private/1024**2,3))

def query(run,driver,guard,pid,native_alive,worker_alive,now):
    paths=[driver/'full.log',driver/'progress.txt',guard/'state.jsonl'];raw=[p.read_bytes() for p in paths]
    if dict(zip(PINS,[sha256(b).hexdigest() for b in raw]))!=PINS:return None
    rows=[json.loads(line) for line in raw[2].splitlines()];need(len(rows)==2 and rows[0]['status']=='owned_job_ready' and rows[1]['status']=='finished' and rows[1]['exit_code']==0xc00000fd and not(native_alive or worker_alive),'wrong terminal state');finish=unix(rows[-1]['utc']);need(finish<=now<unix(rows[-1]['deadline']) and rows[-1]['deadline']=='2026-12-01T09:00:00+08:00','expired or wrong deadline');progress=raw[1].decode().splitlines();need([r.split(' ',1)[1] for r in progress]==['WAIT_REFERENCE','WAIT_CAPACITY','START_PHYSICAL'],'unexpected primary worker history');start=unix(progress[-1].split(' ')[0]);log=raw[0].decode(errors='replace').splitlines();need('Phase 12 Critical Cell Optimization' in log and 'VCU118_STAGE=route' not in log and not any(re.match(r'^ERROR:|^phys_opt_design completed successfully|^PAIR_SAVED=placed_after_physopt.dcp$',s) for s in log),'not the interrupted pre-route optimization')
    tomb=run/('hs_err_pid'+str(pid)+'.dmp');need(tomb.is_file() and tomb.resolve(strict=True)==tomb and tomb.stat().st_size==0 and abs(tomb.stat().st_mtime-finish)<=3 and abs(tomb.stat().st_ctime-finish)<=3,'no coincident, native-PID-bound crash artifact');need(0<=finish-paths[0].stat().st_mtime<=150,'log end outside incident')
    ts=lambda off:datetime.fromtimestamp(finish+off,timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z');xpath='*[System[Provider[@Name="'+PROVIDER+'"] and EventID=2004 and TimeCreated[@SystemTime>="'+ts(-121)+'" and @SystemTime<="'+ts(2)+'"]]]'
    exe=Path(os.environ['SystemRoot'])/'System32/wevtutil.exe';data=subprocess.check_output([str(exe),'qe','System','/q:'+xpath,'/f:xml','/e:Events','/uni:true','/c:8'],timeout=15);records=E.fromstring(data);need(len(records)==1,'missing or ambiguous authoritative Windows incident');ev=event_record(records[0],pid,start,finish)
    return dict(scope='Original guarded job exited abnormally during whole-host commit exhaustion. The native-PID crash artifact is EMPTY; it provides no backtrace or definite root cause. No native Vivado exit code is available.',**ev,guarded_tree_exit_hex='0xC00000FD',native_exit_code=None,finished_utc=rows[-1]['utc'],empty_native_dump=True,terminal_evidence_sha256=dict(PINS))
