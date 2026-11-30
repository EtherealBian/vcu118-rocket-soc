#!/usr/bin/env python3
"""Elaborate complete paired ChipTops and compare physical-input hierarchy and named interfaces."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
from xml.etree import ElementTree as ET

HERE=Path(__file__).resolve().parent
M=runpy.run_path(str(HERE/'check-mega-class-dcache.py'))
need,only,port,h,seals=(M[k] for k in ('need','only','port','h','seals'))

def evidence(rows):return sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def wiring(mods,alt,widths):
    for name,t in [('frontend','BoomFrontend'),('dcache','BoomNonBlockingDCache'),('core','BoomCore'),('lsu','LSU')]:
        need(any(i.get('name')==name and i.get('defName')==t for i in mods['BoomTile'].findall('instance')), 'incorrect tile child')
    tmp=ET.Element('r'); net=ET.SubElement(tmp,'netlist')
    for n in (M['TOP'],M['PARENT'],M['CHILD']):net.append(mods[n])
    M['wiring'](tmp,alt)
    i=only((i for i in mods['BoomFrontend'].findall('instance') if i.get('defName')=='ICache'),'icache')
    need(i.get('name')=='icache','incorrect frontend child')
    side={'vcu_rows_a':('vcu_rows_a',16),'vcu_rows_b':('vcu_rows_b',16),'vcu_row_sel':('_GEN_133',1)}
    sidepins={p.get('name') for p in i.findall('port') if p.get('name').startswith('vcu_')};need(sidepins==(set(side) if alt else set()),'unexpected sideband set')
    if alt:
        for n,(wire,bits) in side.items():
            r=port(i,n,'in'); decl=only((a for a in mods['ICache'].findall('var') if a.get('name')==n),n)
            need(r.get('name')==wire and decl.get('dir')=='input' and widths[decl.get('dtype_id')]==widths[r.get('dtype_id')]==bits,'wrong row sideband')
    for b in (0,1):
        for w in range(8):
            name=f'dataArrayB{b}Way_{w}'; inst=only((v for v in mods['ICache'].findall('instance') if v.get('name')==name and v.get('defName')==name),name)
            r=port(inst,'RW0_addr','in');need(r.get('name')==('writeAddr_0' if b else 'writeAddr') and widths[r.get('dtype_id')]==8,'RAM way on wrong row')
    return i


def one(kit,folder,tool,alt,ref):
    seal=seals(kit); files=(kit/'sources.f').read_text().splitlines(); need(h(kit/'CANDIDATE.sha256')==ref['candidate_sha256' if alt else 'base_sha256'] and h(kit/'sources.f')==ref['sources_f_sha256'],'incorrect physical kit')
    std=(tool.parent.parent/'share/verilator/include/verilated_std.sv').resolve(strict=True); env=dict(HOME=os.environ['HOME'],PATH='/usr/bin:/bin',LC_ALL='C',VERILATOR_ROOT=str(std.parent.parent),LD_LIBRARY_PATH=str(tool.parent.parent/'lib'))
    folder.mkdir(); logfile=folder/'parser.log';xml=folder/'chip.xml'
    with logfile.open('xb') as f:subprocess.run([tool,'--xml-only','--xml-output',xml,'--Mdir',folder,'-DSYNTHESIS','--top-module','ChipTop','-Wno-fatal','-F',kit/'sources.f'],stdout=f,stderr=subprocess.STDOUT,cwd=folder,env=env,check=True,timeout=420)
    warnings=[]
    for line in logfile.read_text().splitlines():
        if line.startswith('%'):
            m=re.fullmatch(r'%Warning-(TIMESCALEMOD|WIDTHEXPAND): (.+?):(\d+):(\d+): (.+)',line);need(m,'unexpected parser diagnostic')
            f=Path(m[2]).relative_to(kit).as_posix();need(f in seal,'unsealed warning source');warnings.append((m[1],f,m[3],m[4],m[5]))
    locs={}; mods={}; closure={}; graph={}; tops=[];special={}; widths={}; ignored=('<built-in>','<command-line>',str(kit/'sources.f'),str(std))
    keep={'BoomTile','BoomFrontend','ICache',M['TOP'],M['PARENT'],M['CHILD']}
    for _,el in ET.iterparse(str(xml),events=('end',)):
        if el.tag=='file':
            n=el.attrib['filename']; i=el.attrib['id'];need(i not in locs or locs[i]==n,'contradictory file id');locs[i]=n
        elif el.tag=='cell':
            n=el.attrib['hier'];need(n not in graph,'duplicate physical hierarchy');graph[n]=el.attrib['submodname']
        elif el.tag=='module':
            n=el.attrib['name']; need(n not in closure,'duplicate definition');f=Path(locs[el.attrib['loc'].split(',')[0]]).relative_to(kit).as_posix();need(f in files,'unknown module source');closure[n]=f
            if el.get('topModule')=='1':tops.append(n)
            if n in keep:
                group=ET.Element('module',el.attrib)
                for a in el:
                    if a.tag in ('instance','var'):group.append(a)
                mods[n]=group
            el.clear()
        elif el.tag=='basicdtype':widths[el.get('id')]=abs(int(el.get('left','0'))-int(el.get('right','0')))+1
    parsed={Path(v).relative_to(kit).as_posix() for v in set(locs.values())-set(ignored)}
    need(parsed==set(files) and tops==['ChipTop'] and list(graph.values()).count('BoomTile')==1 and graph.get('ChipTop.system.tile_prci_domain.element_reset_domain_boom_tile')=='BoomTile','different parsed files or core count')
    i=wiring(mods,alt,widths)
    if alt:
        r=port(i,'vcu_rows_b','in');r.set('name','vcu_rows_a')
        try:wiring(mods,alt,widths)
        except ValueError as exc:need(str(exc)=='wrong row sideband','unexpected negative')
        else:raise ValueError('crossed fallback/F3 row accepted')
        r.set('name','vcu_rows_b');wiring(mods,alt,widths)
    return (dict(kit_sha256=h(kit/'CANDIDATE.sha256'),parsed_files=len(parsed),module_definitions=len(closure),instantiated_cells=len(graph),elaborated_source_files=len(set(closure.values())),warning_counts=dict(Counter(w[0] for w in warnings)),frontend_row_ports=(3 if alt else 0),data_way_addresses=16,mshr_count=8),sorted(warnings),graph,closure)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ('base','candidate','verilator_bin','fresh'):ap.add_argument(n,type=Path)
    a=ap.parse_args(); tool=a.verilator_bin.resolve(strict=True); ref=json.loads((HERE.parent/'docs/perf-mega175-timing-pair.json').read_bytes()); prev=json.loads((HERE.parent/'docs/perf-mega175-mshr-dcache.json').read_bytes());need(h(tool)==prev['parser_sha256'] and h(tool.parent.parent/'share/verilator/include/verilated_std.sv')==prev['tool_std_sha256'],'wrong translator');out=a.fresh.resolve(); kits=[a.base.resolve(strict=True),a.candidate.resolve(strict=True)];need(not out.exists() and all(out!=k and out not in k.parents and k not in out.parents for k in kits),'fresh disjoint output required');out.mkdir(mode=0o700)
    b,c=[one(k,out/n,tool,alt,ref) for alt,(k,n) in enumerate(zip(kits,['base','candidate']))]; need(b[1:]==c[1:],'hierarchy, warning sites or module source mapping changed'); result=dict(scope='Full ChipTop elaboration and targeted port checks. No FPGA shell timing, sequential equivalence or board score.',parser_sha256=h(tool),base=b[0],candidate=c[0],all_warning_sites_and_messages_sha256=evidence(b[1]),hierarchy_sha256=evidence(b[2]),module_source_map_sha256=evidence(b[3]),rejected='F3 row connected to fallback row');(out/'result.json').write_bytes((json.dumps(result,indent=2)+'\n').encode());print(json.dumps(result,indent=2))
