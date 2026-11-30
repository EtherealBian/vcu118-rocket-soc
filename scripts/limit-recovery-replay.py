#!/usr/bin/env python3
"""Stop only the already-qualified Linux replay at a wall-clock cutoff, or disarm on natural exit."""
import argparse
import ctypes
from datetime import datetime
import os
from pathlib import Path
import platform
import re
import runpy
import select
import signal
import time


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pid',type=int);p.add_argument('folder',type=Path);p.add_argument('firmware',type=Path);p.add_argument('deadline');a=p.parse_args();end=datetime.fromisoformat(a.deadline)
    if end.utcoffset() is None or a.pid<=1 or platform.machine()!='x86_64' or ctypes.sizeof(ctypes.c_void_p)!=8: raise ValueError('require explicit timezone, valid PID and native x86-64 Linux')
    # Focal Python predates the wrappers. Use this system's native syscall header rather than guessing syscall numbers.
    hdr=Path('/usr/include/x86_64-linux-gnu/asm/unistd_64.h').read_text();lib=ctypes.CDLL(None,use_errno=True);lib.syscall.restype=ctypes.c_long
    def syscall(name,*args):
        (n,)=re.findall(r'^#define __NR_'+name+r' (\d+)$',hdr,re.M);rc=lib.syscall(ctypes.c_long(int(n)),*args)
        if rc<0:raise OSError(ctypes.get_errno(),name)
        return rc
    api=runpy.run_path(str(Path(__file__).with_name('review-mega-recovery-entry.py')));out=a.folder.resolve(strict=True);fw=a.firmware.resolve(strict=True)
    fd=syscall('pidfd_open',ctypes.c_int(a.pid),ctypes.c_uint(0))
    try:
        api['live'](a.pid,out,fw);poll=select.poll();poll.register(fd,select.POLLIN);print('ARMED_MATCHED_REPLAY',flush=True)
        while True:
            left=end.timestamp()-time.time()
            if poll.poll(max(0,min(10000,int(left*1000)))):print('REPLAY_EXITED_BEFORE_CUTOFF',flush=True);return
            if time.time()>=end.timestamp():
                try:api['live'](a.pid,out,fw)
                except FileNotFoundError:
                    if poll.poll(500):return
                    raise
                try:syscall('pidfd_send_signal',ctypes.c_int(fd),ctypes.c_int(signal.SIGTERM),ctypes.c_void_p(),ctypes.c_uint(0))
                except ProcessLookupError:return
                print('DEADLINE_SIGTERM_TO_VERIFIED_REPLAY',flush=True);return
    finally:os.close(fd)

if __name__=='__main__':main()
