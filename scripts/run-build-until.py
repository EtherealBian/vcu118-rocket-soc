#!/usr/bin/env python3
"""Run ONE owned Windows build tree up to an absolute time. Does not attach to existing jobs."""
import argparse
import ctypes as C
from ctypes import wintypes as W
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def instant(s):
    t=datetime.fromisoformat(s)
    if t.utcoffset() is None: raise ValueError('deadline must include an explicit UTC offset')
    return t.timestamp()


class Basic(C.Structure):
    _fields_=[('proc_time',C.c_int64),('job_time',C.c_int64),('flags',W.DWORD),('minws',C.c_size_t),('maxws',C.c_size_t),('active',W.DWORD),('affinity',C.c_size_t),('priority',W.DWORD),('scheduling',W.DWORD)]
class Limits(C.Structure):
    _fields_=[('basic',Basic),('io_counters',C.c_uint64*6),('process_memory',C.c_size_t),('job_memory',C.c_size_t),('peak_process_memory',C.c_size_t),('peak_job_memory',C.c_size_t)]


class Job:
    def __init__(self,max_job_bytes=None):
        k=self.k=C.WinDLL('kernel32',use_last_error=True)
        for n,ret,args in [('CreateJobObjectW',W.HANDLE,[W.LPVOID,W.LPCWSTR]),('SetInformationJobObject',W.BOOL,[W.HANDLE,C.c_int,W.LPVOID,W.DWORD]),('AssignProcessToJobObject',W.BOOL,[W.HANDLE,W.HANDLE]),('CloseHandle',W.BOOL,[W.HANDLE])]:
            f=getattr(k,n);f.argtypes=args;f.restype=ret
        self.handle=k.CreateJobObjectW(None,None)
        if not self.handle:raise C.WinError(C.get_last_error())
        lim=Limits();lim.basic.flags=0x2000  # KILL_ON_JOB_CLOSE; no inherited handle/no breakaway grants.
        if max_job_bytes is not None:
            lim.basic.flags |= 0x200  # JOB_OBJECT_LIMIT_JOB_MEMORY, only on this newly created tree.
            lim.job_memory=max_job_bytes
        if not k.SetInformationJobObject(self.handle,9,C.byref(lim),C.sizeof(lim)):
            err=C.get_last_error();self.close();raise C.WinError(err)
    def attach(self,p):
        if not self.k.AssignProcessToJobObject(self.handle,W.HANDLE(int(p._handle))): raise C.WinError(C.get_last_error())
    def close(self):
        if self.handle:
            if not self.k.CloseHandle(self.handle): raise C.WinError(C.get_last_error())
            self.handle=None


class PerfInfo(C.Structure):
    _fields_=[('size',W.DWORD)]+[(n,C.c_size_t) for n in 'commit limit peak total available cache kernel paged nonpaged page'.split()]+[(n,W.DWORD) for n in ('handles','processes','threads')]

def headroom_mib():
    ps=C.WinDLL('psapi',use_last_error=True);f=ps.GetPerformanceInfo;f.argtypes=[C.POINTER(PerfInfo),W.DWORD];f.restype=W.BOOL;data=PerfInfo();data.size=C.sizeof(data)
    if not f(C.byref(data),data.size):raise C.WinError(C.get_last_error())
    return data.available*data.page//2**20,(data.limit-data.commit)*data.page//2**20

def reserve_stop(phys,commit,below_since,now):
    if commit<2048:return True,now
    if phys>=1024 and commit>=4096:return False,None
    start=now if below_since is None else below_since
    return now-start>=20,start

def run(until,out,cmd,*,resource_guard=False):
    if os.name!='nt':raise ValueError('Windows only')
    end=instant(until); cmd=list(cmd)
    if cmd[:1]==['--']:cmd=cmd[1:]
    if not cmd or not Path(cmd[0]).is_absolute() or not Path(cmd[0]).is_file():raise ValueError('need an explicit executable')
    out.mkdir(mode=0o700,exist_ok=False); log=out/'state.jsonl'
    def note(status,**items):
        with log.open('a',encoding='ascii') as f:f.write(json.dumps(dict(status=status,utc=datetime.now(timezone.utc).isoformat(),deadline=until,**items))+'\n')
    if time.time()>=end:note('expired_before_launch');return 124
    p=None;job=Job(40*1024**3 if resource_guard else None);low_since=None;last_sample=0
    try:
        with (out/'console.log').open('xb') as f:
            p=subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),'--worker',until,*cmd],stdin=subprocess.PIPE,stdout=f,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
            job.attach(p);note('owned_job_ready',worker_pid=p.pid)
            if time.time()>=end:note('expired_before_release');return 124
            p.stdin.write(b'GO\n');p.stdin.close()
            while True:
                remaining=end-time.time()
                if remaining<=0:
                    job.close();note('stopped_at_cutoff',warning='Only complete checkpoints may be reused. Never accept a file being written at the cutoff.');return 124
                if resource_guard and time.monotonic()-last_sample>=1:
                    last_sample=time.monotonic();phys,commit=headroom_mib();stop,low_since=reserve_stop(phys,commit,low_since,last_sample)
                    if stop:
                        job.close();note('stopped_for_host_reserve',available_physical_MiB=phys,available_commit_MiB=commit,warning='Only this diagnostic tree was stopped; no retry.');return 125
                try:rc=p.wait(timeout=min(0.5,remaining))
                except subprocess.TimeoutExpired:continue
                note('finished',exit_code=rc);return rc
    finally:
        job.close()
        if p is not None:
            if not p.stdin.closed:p.stdin.close()
            p.wait(timeout=15)


if __name__=='__main__':
    if sys.argv[1:2]==['--worker']:
        if sys.stdin.buffer.readline()!=b'GO\n' or time.time()>=instant(sys.argv[2]):sys.exit(124)
        sys.exit(subprocess.run(sys.argv[3:]).returncode)
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('deadline');a.add_argument('logdir',type=Path);a.add_argument('command',nargs=argparse.REMAINDER);v=a.parse_args();sys.exit(run(v.deadline,v.logdir,v.command))
