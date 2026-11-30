#!/usr/bin/env python3
"""Offline recovery-policy regression. Synthetic control-flow tests never invoke Vivado or hardware."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
import os
import re
import runpy
import tempfile
try:
    import tkinter
except ImportError:
    tkinter=None
import unittest

HERE=Path(__file__).resolve().parents[1]/'scripts';M=runpy.run_path(str(HERE/'recover-mega-timing-pair.py'));G=runpy.run_path(str(HERE/'review-mega-pair-route-evidence.py'));END=M['END'];DEAD=M['CUTOFF'];FILES=M['FILES']

class Policy(unittest.TestCase):
    def action(self,**changes):
        d=dict(state='failed',rc=1,i=0,partial=[],reports_exist=False,claimed=False,reason='allocation failure reported',now=END-21600);d.update(changes);return M['policy'](**d)
    def test_failure_boundaries(self):
        for i in range(3):self.assertEqual(self.action(i=i),'route_diagnostic')
        for i in (3,4):self.assertEqual(self.action(i=i),'capture_only');self.assertEqual(self.action(i=i,reports_exist=True),'inspect_existing_reports')
        for changes,want in [({'state':'live_or_unconfirmed_exit'},'preserve_primary'),({'state':'unconfirmed_terminal'},'manual_terminal_review'),({'state':'succeeded'},'manual_terminal_review'),({'state':'user_stop','i':4},'preserve_user_stop'),({'reason':None},'manual_failure_review'),({'claimed':True},'one_shot_already_claimed'),({'partial':['post_route.dcp']},'manual_incomplete_checkpoint_review'),({'now':END-15299},'insufficient_route_window'),({'i':3,'now':END-1799},'insufficient_capture_window')]:self.assertEqual(self.action(**changes),want)
        for state in ('live_or_unconfirmed_exit','failed','succeeded','user_stop'):
            self.assertEqual(self.action(state=state,now=END),'stop_at_cutoff');self.assertEqual(self.action(state=state,now=END+1),'stop_at_cutoff')
    def test_failure_classification(self):
        why=M['failure_kind']; self.assertIsNotNone(why("terminate called after throwing an instance of 'std::bad_alloc'",1));self.assertIsNotNone(why('unexpected native exit',-1073740940));self.assertIsNotNone(why('unexpected native exit',3221225477));self.assertIsNone(why('unexplained stop',1));self.assertIsNone(why('WARNING: out of memory in prior job',1));self.assertIsNone(why('# simulated bad allocation',1));self.assertIsNone(why('ERROR: DRC conflicts\nout of memory',1));self.assertIsNone(why('Interrupted by user',3221225477))
    def test_lifecycle(self):
        t=datetime(2026,11,30,10,tzinfo=timezone.utc);ev=[{'deadline':DEAD,'status':'owned_job_ready','worker_pid':234,'utc':t.isoformat()}];prog=(t+timedelta(seconds=3)).isoformat()+' START_PHYSICAL\n'+(t+timedelta(seconds=19)).isoformat()+' STOPPED: Vivado exited -1073740940; inspect the failing stage';end=dict(deadline=DEAD,status='finished',exit_code=1,utc=(t+timedelta(seconds=20)).isoformat());e=ev+[end];now=t.timestamp()+30
        self.assertEqual(M['lifecycle'](ev,prog,False,False,now)[0],'live_or_unconfirmed_exit')
        for native,worker in [(True,False),(False,True)]:self.assertEqual(M['lifecycle'](e,prog,native,worker,now)[0],'live_or_unconfirmed_exit')
        self.assertEqual(M['lifecycle'](e,prog,False,False,now),('failed',-1073740940));self.assertEqual(M['lifecycle'](ev+[{**end,'status':'stopped_at_cutoff'}],prog,False,False,now)[0],'cutoff');self.assertEqual(M['lifecycle'](e,prog.replace('STOPPED: Vivado exited -1073740940; inspect the failing stage','manual stop'),False,False,now)[0],'unconfirmed_terminal');self.assertEqual(M['lifecycle'](e,prog,False,False,END)[0],'cutoff')
        with self.assertRaises(ValueError):M['lifecycle'](ev+[{**end,'deadline':'2027-12-01T09:00:00+08:00'}],prog,False,False,now)
        with self.assertRaises(ValueError):M['lifecycle'](e,prog.replace('START_PHYSICAL','WAIT_CAPACITY'),False,False,now)
    def test_checkpoint_order(self):
        fn=M['accepted_stages']
        with tempfile.TemporaryDirectory() as tmp:
            obj=Path(tmp);(obj/FILES[0]).write_bytes(b'fixture'); self.assertEqual(fn(obj,''),(0,[]));new=obj/FILES[1];new.write_bytes(b'partial');self.assertEqual(fn(obj,''),(0,[FILES[1]]));txt='Command: phys_opt_design -directive Explore\nphys_opt_design completed successfully\n'+"INFO: [Common 17-1381] The checkpoint '"+new.as_posix()+"' has been generated.\nPAIR_SAVED="+new.name+'\n';self.assertEqual(fn(obj,txt),(1,[]));self.assertEqual(fn(obj,txt.replace('phys_opt_design completed successfully','no completion')),(0,[FILES[1]]))
            with self.assertRaises(ValueError):fn(obj,'Command: opt_design\n'+txt)
            (obj/FILES[3]).write_bytes(b'partial');self.assertEqual(fn(obj,txt),(1,[FILES[3]]))
        # Files above are only a model of stage order. Actual execute also requires a CRC/SHA-validated DCP.
    def test_latest_not_just_first_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj=Path(tmp);(obj/FILES[0]).write_bytes(b'fixture');seq=[]
            for i in range(1,5):
                name=FILES[i];p=obj/name;p.write_bytes(b'fixture');cmd,option=M['TASKS'][i+2];seq.extend(['Command: '+cmd+(' -directive '+option if option else ''),cmd+' completed successfully',"INFO: [Common 17-1381] The checkpoint '"+p.as_posix()+"' has been generated."])
                if i==1:seq.append('PAIR_SAVED='+name)
                self.assertEqual(M['accepted_stages'](obj,'\n'.join(seq)),(i,[]))
            (obj/FILES[2]).unlink();latest,part=M['accepted_stages'](obj,'\n'.join(seq));self.assertEqual(latest,1);self.assertEqual(part,list(FILES[2:]))
    def simulate(self,mode,approved=True,period='5.714'):
        old=os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/'out';interp=tkinter.Tcl();interp.call('set','argc',5);interp.call('set','argv',tuple([mode,str(root/'checkpoint.dcp'),'a'*64,str(out),str(root/'ticket.json')]));interp.call('set','gate_ok',int(approved));interp.call('set','period',period)
            interp.eval('''set ops {}; rename puts unused_puts;proc puts {args} {}; rename exec disabled_exec; proc exec {args} {if {[llength $args]!=10 || [lindex $args 4] ne {--tcl-ticket} || !$::gate_ok} {error denied};return "NATIVE_TICKET_OK [lindex $args 8]"};proc version {args} {return 2024.2}; proc set_param {args} {};proc open_checkpoint {args} {lappend ::ops open};proc get_clocks {args} {return cpu};proc get_cells {args} {return chiptop0};proc current_design {} {return current};proc get_property {k obj} {return [expr {$k eq "PERIOD"?$::period:"xcvu9p-flga2104-2L-e"}]};proc route_design {args} {if {$args ne {-directive Explore}} {error directive};lappend ::ops route};proc write_checkpoint {p} {if {[file tail $p] ne {routed_diagnostic.dcp}} {error checkpoint};lappend ::ops write};foreach cmd {report_route_status report_timing_summary report_timing check_timing report_cdc report_drc report_clock_interaction report_clocks report_bus_skew report_pulse_width report_methodology report_utilization report_io report_exceptions} {proc $cmd {args} {lappend ::ops [lindex [info level 0] 0]}}''')
            try:
                if approved and period=='5.714':interp.call('source',M['SCRIPT'].as_posix());ops=tuple(str(k).lstrip(':') for k in interp.splitlist(interp.getvar('ops')));self.assertEqual(ops[:3],('open','route','write') if mode=='route_diagnostic' else ('open','report_route_status','report_timing_summary'));self.assertEqual(ops.count('report_exceptions'),3);self.assertEqual(ops.count('write'),int(mode=='route_diagnostic'))
                else:
                    with self.assertRaises(tkinter.TclError):interp.call('source',M['SCRIPT'].as_posix())
                    self.assertNotIn('route',interp.splitlist(interp.getvar('ops')));self.assertFalse((out/'reports').exists())
            finally:os.chdir(old)
    @unittest.skipIf(tkinter is None,'Tcl interpreter not installed')
    def test_tcl_modes_and_early_refusals(self):
        self.simulate('route_diagnostic');self.simulate('capture_only');self.simulate('route_diagnostic',False);self.simulate('route_diagnostic',True,'10.000')

class NativeArchive(unittest.TestCase):
    reports=HERE.parent/'logs/perf-mega175-routed-recovery-av';archive=HERE.parent/'artifacts/perf-mega175-split-impl-d/obj';
    def setUp(self):
        if not self.reports.is_dir() or not self.archive.is_dir():self.skipTest('private regression fixture not present')
    def test_historical_failure_is_not_signoff(self):
        r=G['archived'](self.archive/'routed_before_physopt.dcp',self.reports);self.assertEqual((r['route']['fully_routed'],r['global_timing']['setup']['worst_ns'],r['global_timing']['setup']['failing']),(498213,'-9.237',164801));self.assertEqual((r['coverage']['no_input_delay'],r['coverage']['no_output_delay'],len(r['cdc']['critical_paths'])),(5,6,6));self.assertEqual(r['drc'],{'Warning':135});self.assertEqual(r['reported_bus_skew']['worst_slack_ns'],'19.496');self.assertFalse(r['board_clearance'])
    def test_reject_fabricated_clean_reports(self):
        cdc=(self.reports/'cdc.rpt').read_text();row=next(l for l in cdc.splitlines() if re.match(r'^\s*\d+\s+CDC-7\s+Critical',l));dr=(self.reports/'routed-drc.rpt').read_text();sk=(self.reports/'bus-skew.rpt').read_text();t=(self.reports/'full-timing.rpt').read_text();r=(self.reports/'route-status.rpt').read_text();good=G['route'](r);assert good['all_routable_done'];fewer=re.sub(r'(# of fully routed nets\.+\s*:\s*)498213',r'\g<1>498212',r);self.assertFalse(G['route'](fewer)['all_routable_done'])
        for fn in [lambda:G['cdc'](cdc.replace(row,'',1)),lambda:G['cdc'](cdc.replace(row,row+'\n'+row,1)),lambda:G['drc'](dr.replace('Checks found: 135','Checks found: 0'),True),lambda:G['drc'](dr.replace('Ruledeck: default','Ruledeck: partial'),True),lambda:G['bus_skew'](sk.replace('Slack (MET)','Slack (VIOLATED)',1)),lambda:G['header'](t.replace('Design State      : Routed','Design State      : Fully Placed'),'timing',self.reports/'full-timing.rpt'),lambda:G['header'](t,'timing',self.reports/'stale.rpt'),lambda:G['timing'](re.sub(r'(?m)^(\s*-9\.237\s+-747889\.875\s+)164801',r'\g<1>0',t,count=1))]:
            with self.assertRaises(ValueError):fn()
    def test_actual_physopt_prefix_and_mutants(self):
        rd=HERE.parent/'logs/timing-full-db-driver/full.log';run=HERE.parent/'artifacts/perf-mega175-timing-full-db';target=HERE.parent/'docs/perf-mega175-physopt-pass-one.json'
        if not rd.exists() or not target.exists():self.skipTest('native phase prefix absent')
        v=runpy.run_path(str(HERE/'review-mega-pair-physopt-pass.py'));expected=M['read'](target);self.assertEqual(v['audit'](run,rd),expected);s=rd.read_bytes()[:expected['log_prefix_bytes']].decode().replace('\r\n','\n').split('\nPAIR_SAVED=placed_before_physopt.dcp\n')[1];i=s.index('\nPhase 7 Critical Cell Optimization\n');head,phase=s[:i],s[i:]
        bad=[phase.replace('Optimized 16 nets. Created 27 new instances.','Optimized 16 nets. Created 28 new instances.'),phase.replace('Phase 7 Critical Cell Optimization | Checksum:','missing checksum:'),phase.replace('brinfos_2_valid. Replicated 4 times.','brinfos_2_valid. Replicated 3 times.')]
        for x in bad:
            self.assertNotEqual(x,phase)
            with self.assertRaises(ValueError):v['measure'](head+x)
    def test_prior_real_dcp_schema_is_not_current_identity(self):
        a=M['dcp'](self.archive/'post_place.dcp',2,self.archive.parent,25396);b=M['dcp'](self.archive/'routed_before_physopt.dcp',3,self.archive.parent,25396);self.assertEqual(a['xdc_sha256'],b['xdc_sha256']);self.assertEqual(len(b['qor_tasks']),6);self.assertEqual(b['stage'],'Routed')
        with self.assertRaises((ValueError,FileNotFoundError)):M['verify'](self.archive.parent,self.archive/'routed_before_physopt.dcp',3,25396)
    def test_zero_default_rule_deck_and_rejected_selective_zero(self):
        main=HERE.parent/'artifacts/probe-route-a/drc.rpt';selective=HERE.parent/'logs/pads-cg-typed-d/drc.rpt'
        if not main.exists() or not selective.exists():self.skipTest('private zero-rule cases absent')
        self.assertEqual(G['drc'](main.read_text(),True),{})
        with self.assertRaises(ValueError):G['drc'](selective.read_text(),True)

if __name__=='__main__':unittest.main()
