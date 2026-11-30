#!/usr/bin/env python3
"""Admit the full physical build only with the checked kit, corroborating ChipTop and the same board project/IP inputs."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from xml.etree import ElementTree as ET

HERE=Path(__file__).resolve().parent; DOC=HERE.parent/'docs'
P=runpy.run_path(str(HERE/'prepare-mega-timing-pair.py')); S=runpy.run_path(str(HERE/'review-mega-recovery-synthesis.py')); need=P['need']

def audit(base,backend,kit,setup):
    proof=P['assemble'](base,backend,kit,True); need(proof==P['record']('timing-pair'),'candidate identity drift')
    check=P['record']('timing-chiptop'); need(check['candidate']['kit_sha256']==proof['candidate_sha256'] and check['base']['kit_sha256']==proof['base_sha256'] and all(check['candidate'][k]==v for k,v in dict(parsed_files=549,module_definitions=542,instantiated_cells=1364,frontend_row_ports=3,data_way_addresses=16,mshr_count=8).items()),'wrong ChipTop qualification')
    src=(kit/'sources.f').read_text().splitlines(); ip=S['project_ip'](setup,kit,src); need(ip==P['record']('synth-lineage')['candidate']['project_ip'],'different IP generation or project source order')
    proj=setup/'VCU118FPGATestHarness.xpr'; root=ET.parse(proj).getroot(); constraints=[]
    for el in root.findall("FileSets/FileSet[@Name='constrs_1']/File"):
        n=el.attrib['Path'];need(n.startswith('$PPRDIR/'),'unexpected constraint path'); path=(setup/n[8:]).resolve(strict=True); leaf=path.relative_to(kit).as_posix()
        need([a.get('Val') for a in el.findall('FileInfo/Attr') if a.get('Name')=='UsedIn']==['synthesis','implementation'],'changed use of board constraints');constraints.append(leaf)
    stem='board/chipyard.fpga.vcu118.VCU118FPGATestHarness.Perf175MegaBoomVCU118Config.shell.'
    need(constraints==['shell/xilinx/vcu118/constraints/vcu118-master.xdc',stem+'sdc',stem+'xdc'],'changed board constraint set/order')
    need(not any((setup/'obj').glob('*.dcp')),'init project contains stale design checkpoint')
    state=(setup/'project-state.tcldata').read_bytes();need(len(state)>50000,'missing Vivado input inventory')
    return dict(scope='Generated board project only: no whole-chip synthesis result, STA or board score.',candidate_sha256=proof['candidate_sha256'],project=ip,board_constraint_files=constraints,private_project_state_sha256=sha256(state).hexdigest(),private_xpr_sha256=sha256(proj.read_bytes()).hexdigest(),driver_sha256=sha256((HERE/'implement-mega-timing-pair.tcl').read_bytes()).hexdigest())

if __name__=='__main__':
    if sys.argv[1:2]==['--kit-only'] and len(sys.argv)==3:
        kit=Path(sys.argv[2]).resolve(strict=True); expected=P['record']('timing-pair')['candidate_sha256']
        need(P['h']((kit/P['LOCK']).read_bytes())==expected and len(P['seals'](kit))==589,'incorrect candidate kit or contents');print(expected); sys.exit(0)
    ap=ArgumentParser(description=__doc__)
    for n in ('base','backend','candidate','setup'):ap.add_argument(n,type=Path)
    a=ap.parse_args();print(json.dumps(audit(*(v.resolve(strict=True) for v in (a.base,a.backend,a.candidate,a.setup))),indent=2))
