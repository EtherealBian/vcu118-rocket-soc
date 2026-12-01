#!/usr/bin/env python3
"""Run a new, bounded post-placement comparison and diagnostic route. Never programs hardware."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import time
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
GUARD=runpy.run_path(str(HERE/'run-build-until.py'))
SRC='1b14768b5c293550bb80a18e9bf74f78bb1cffe6d15228edb6d40ec9dde69031'
DRIVER=HERE/'diagnose-mega-placed-route.tcl'

def need(x,s):
    if not x:raise ValueError(s)

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def run(src,root,tool,until):
    end=GUARD['instant'](until);need(os.name=='nt' and time.time()<end and (end-time.time())<=24*3600,'new offline run needs a finite time budget of at most 24 hours')
    need(not root.exists() and root.parent.is_dir() and src.name=='placed_before_physopt.dcp' and tool.name.lower()=='vivado.bat' and root not in src.parents and src.parent not in root.parents,'require a new independent output')
    need(json.loads((HERE.parent/'docs/perf-mega175-timing-placement.json').read_bytes())['candidate']['checkpoint_sha256']==sha(src)==SRC,'placement identity mismatch');
    with ZipFile(src) as z:need(z.testzip() is None,'incomplete input checkpoint')
    root.mkdir();status=root/'status.jsonl';start=Path.cwd();driver_id=sha(DRIVER);src_id=sha(src)
    def note(event,**kw):
        with status.open('a',encoding='utf8') as f:f.write(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(),event=event,**kw))+'\n')
    note('admitted',input_sha256=src_id,driver_sha256=driver_id,until=until,job_limit_GiB=40,hardware_actions=False)
    try:
        for step in ('capture','route'):
            stable=0;note('waiting_for_memory',stage=step)
            while stable<3:
                need(time.time()+30<end,'time budget exhausted before stage');free,commit=GUARD['headroom_mib']();stable=stable+1 if free>=12288 and commit>=18432 else 0
                if stable<3:time.sleep(5)
            need(sha(src)==src_id and sha(DRIVER)==driver_id,'changed input or driver');wd=root/(step+'-driver');wd.mkdir();output=root/step;os.chdir(wd);note('stage_started',stage=step)
            args=[str(Path(os.environ['SystemRoot'])/'System32/cmd.exe'),'/d','/c',str(tool),'-mode','batch','-nojournal','-log','vivado.log','-source',DRIVER.as_posix(),'-tclargs',step,src.as_posix(),output.as_posix(),Path(sys.executable).as_posix()];rc=GUARD['run'](until,wd/'guard',args,resource_guard=True);os.chdir(start);need(rc==0,f'{step} failed: {rc}')
            lines=(wd/'vivado.log').read_text(errors='replace').splitlines();need(lines.count('PAIR_RESTART_INPUT '+step+' '+src_id)==lines.count('PAIR_RESTART_REPORTS_WRITTEN '+step)==1 and not any(x.startswith('ERROR:') for x in lines),'incomplete Vivado report set');reports=['timing.rpt','cpu-setup.tsv','cpu-detail.rpt','route.rpt'];routed=None
            if step=='route':
                reports+=['cpu-min.rpt','coverage.rpt','cdc.rpt','drc.rpt','interactions.rpt','clocks.rpt','bus-skew.rpt','pulse-width.rpt','methodology.rpt','utilization.rpt','exception-coverage.rpt','ignored.rpt','io.rpt'];need(lines.count('route_design completed successfully')==1 and lines.count('PAIR_RESTART_ROUTED_CHECKPOINT_SAVED')==1,'router did not finish');p=output/'routed_diagnostic.dcp'
                with ZipFile(p) as z:need(z.testzip() is None,'partial route checkpoint')
                routed=sha(p)
            need(all((output/n).is_file() and (output/n).stat().st_size>0 for n in reports),'missing native report');note('stage_finished',stage=step,reports={n:sha(output/n) for n in reports},checkpoint_sha256=routed,log_sha256=sha(wd/'vivado.log'))
        note('diagnostic_only_no_bit')
    except Exception as e:note('stopped',error=str(e));raise
    finally:os.chdir(start)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('fresh',type=Path);p.add_argument('vivado',type=Path);p.add_argument('until');a=p.parse_args();run(a.source.resolve(strict=True),a.fresh.absolute(),a.vivado.resolve(strict=True),a.until)
