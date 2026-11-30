"""No Vivado, socket, event-log writes, OS memory changes or hardware in these tests."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as E
import copy
import json
import os
import runpy
import sys
import tempfile
import unittest

HERE=Path(__file__).resolve().parents[1]/'scripts';R=runpy.run_path(str(HERE/'recover-mega-timing-pair.py'));X=runpy.run_path(str(HERE/'review-mega-host-exhaustion.py'));G=R['J']

class Incident(unittest.TestCase):
    def fixture(self):
        self.pid=3729;self.start=1800000000;self.end=self.start+3000
        def ts(t):return datetime.fromtimestamp(t,timezone.utc).isoformat()
        S=X['ES'];U=X['RS'];root=E.Element(S+'Event');sy=E.SubElement(root,S+'System');E.SubElement(sy,S+'Provider',Name=X['PROVIDER']);E.SubElement(sy,S+'EventID').text='2004';E.SubElement(sy,S+'Channel').text='System';E.SubElement(sy,S+'EventRecordID').text='543';E.SubElement(sy,S+'TimeCreated',SystemTime=ts(self.end-60));info=E.SubElement(E.SubElement(root,S+'UserData'),U+'MemoryExhaustionInfo');mem=E.SubElement(info,U+'SystemInfo');E.SubElement(mem,U+'SystemCommitLimit').text=str(60*2**30);E.SubElement(mem,U+'SystemCommitCharge').text=str(60*2**30-250*2**20);p=E.SubElement(E.SubElement(info,U+'ProcessInfo'),U+'Process_1');E.SubElement(p,U+'ID').text=str(self.pid);E.SubElement(p,U+'Name').text='vivado.exe';E.SubElement(p,U+'CreationTime').text=ts(self.start+0.52);E.SubElement(p,U+'CommitCharge').text=str(30*2**30);return root
    def test_os_correlation_and_negatives(self):
        root=self.fixture();call=lambda r:X['event_record'](r,self.pid,self.start,self.end);self.assertEqual(call(root)['free_commit_MiB'],250);S=X['ES'];U=X['RS'];
        for path,attr,value in [(S+'System/'+S+'EventID',None,'1000'),(S+'System/'+S+'Channel',None,'Application'),(S+'System/'+S+'Provider','Name','different'),(S+'System/'+S+'TimeCreated','SystemTime','2001-01-01T01:00:00Z'),('.//'+U+'ID',None,'3730'),('.//'+U+'Name',None,'other.exe'),('.//'+U+'CreationTime',None,'2001-02-01T00:00:00Z'),('.//'+U+'SystemCommitCharge',None,str(58*2**30))]:
            altered=copy.deepcopy(root);node=altered.find(path)
            if attr:node.set(attr,value)
            else:node.text=value
            with self.assertRaises(ValueError):call(altered)
        dup=copy.deepcopy(root);proc=dup.find('.//'+U+'ProcessInfo');proc.append(copy.deepcopy(list(proc)[0]));
        with self.assertRaises(ValueError):call(dup)
    def test_keeps_manual_controls(self):
        par=dict(state='corroborated_host_failure',rc=None,i=0,partial=[],reports_exist=False,claimed=False,reason='pinned_guard_exit_and_native_os_exhaustion',now=R['END']-20000);p=R['policy'];self.assertEqual(p(**par),'route_diagnostic');
        for changes,status in [({'reason':'unsupported supervisor status'},'manual_failure_review'),({'state':'unconfirmed_terminal'},'manual_terminal_review'),({'i':1},'manual_failure_review'),({'rc':0xc00000fd},'manual_failure_review'),({'partial':['post_place.dcp']},'manual_incomplete_checkpoint_review'),({'claimed':True},'one_shot_already_claimed'),({'state':'live_or_unconfirmed_exit'},'preserve_primary'),({'now':R['END']},'stop_at_cutoff')]:self.assertEqual(p(**{**par,**changes}),status)
        self.assertIsNone(R['failure_kind']('no native error recorded',0xc00000fd))
    def test_different_primary_files_do_not_trigger_os_query(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);dr=d/'work';g=d/'guard';dr.mkdir();g.mkdir();(dr/'full.log').write_text('dummy');(dr/'progress.txt').write_text('START_PHYSICAL');(g/'state.jsonl').write_text('dummy');fn=X['query']
            with mock.patch.object(fn.__globals__['subprocess'],'check_output',side_effect=AssertionError('unexpected OS query')):
                self.assertIsNone(fn(d,dr,g,4,False,False,R['END']-20000))

class ResourceGuard(unittest.TestCase):
    def test_low_memory_policy(self):
        p=G['reserve_stop'];self.assertEqual(p(50000,2047,None,1),(True,1));self.assertEqual(p(512,8192,None,1),(False,1));self.assertEqual(p(512,8192,1,21),(True,1));self.assertEqual(p(4096,3000,10,29),(False,10));self.assertEqual(p(1200,4200,10,25),(False,None))
    @unittest.skipUnless(os.name=='nt','Windows Job Object')
    def test_kill_only_owned_tree_before_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);f=G['run'];end=(datetime.now(timezone.utc)+timedelta(seconds=20)).isoformat();cmd=[sys.executable,'-c','import time;time.sleep(15)'];
            with mock.patch.dict(f.__globals__,{'headroom_mib':lambda:(2000,1010)}):rc=f(end,d/'guard',cmd,resource_guard=True)
            rows=[json.loads(l) for l in (d/'guard/state.jsonl').read_text().splitlines()];self.assertEqual(rc,125);self.assertEqual([r['status'] for r in rows],['owned_job_ready','stopped_for_host_reserve']);self.assertEqual(rows[-1]['available_commit_MiB'],1010)
if __name__=='__main__':unittest.main()
