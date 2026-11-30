#!/usr/bin/env python3
"""Read only the saved, pre-physopt full-chip placement. Compare native estimates at the same stage."""
import argparse
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
from xml.etree import ElementTree as ET
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
S=runpy.run_path(str(HERE/'review-mega-pair-synthesis.py'));need,doc,digest,portable,TOP=(S[k] for k in ('need','doc','digest','portable','TOP'))


def single(rx,s):
    out=re.findall(rx,s,re.M);need(len(out)==1,'missing or repeated '+rx);return out[0]


def physical_actions(portion,reference):
    # Only the placer-internal global-placement phase, not later explicit physopt.
    g=portion.split('\nPhase 2 Global Placement\n');need(len(g)==2,'missing global placement');phase=g[1].split('\nPhase 3 Detail Placement\n')[0]
    tables=re.findall(r'^Summary of Physical Synthesis Optimizations\n=+\n([\s\S]+?^\|  Total [^\n]+\|$)',phase,re.M);table=[t for t in tables if '|  Very High Fanout ' in t and '|  BRAM Register ' in t];need(len(table)==1,'missing or ambiguous physical synthesis summary')
    rows=re.findall(r'^\|\s+([^|]+?)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*\d+:\d+:\d+\s*\|$',table[0],re.M);stats={k.strip():list(map(int,values[:3])) for k,*values in rows};need(len(stats)==len(rows) and all(stats['Total'][i]==sum(x[i] for k,x in stats.items() if k!='Total') for i in range(3)),'physical action totals disagree')
    push=re.findall(r'^INFO: \[Physopt 32-665\] Processed cell (\S+)\. (\d+) registers were pushed out\.$',phase,re.M);need(stats['BRAM Register']==[sum(int(n) for _,n in push),0,len(push)] and len(set(c for c,_ in push))==len(push),'BRAM messages and table disagree');cells={}
    for cell,n in push:
        m=re.fullmatch(r'chiptop0/system/tile_prci_domain/element_reset_domain_boom_tile/dcache/data/array_([0-7])_([01])/array_0_0_ext/mem_0_([01])/ram_reg',cell);need(m and n=='64','unrecognized pushed-out memory');cells[tuple(map(int,m.groups()))]=int(n)
    expect=set() if reference else {(way,1,half) for way in range(8) for half in range(2)};need(set(cells)==expect,'a different set of BRAM instances was optimized')
    return dict(columns=['added_cells','removed_cells','optimized_cells_or_nets'],bram_register=stats['BRAM Register'],very_high_fanout=stats['Very High Fanout'],total=stats['Total'],dcache_read_lanes=sorted({lane for _,lane,_ in cells}),dcache_ways=sorted({way for way,_,_ in cells}),halves_per_way=2 if cells else 0,registers_per_half=64 if cells else 0)


def region_sizes(portion,rda):
    part=single(r'^INFO: \[Place 30-612\] Post-Placement Estimated Congestion\s*\n([\s\S]+?)^Phase 4\.3\.1 Print Estimated Congestion \| Checksum: [0-9a-f]+$',portion);slices=re.split(r'^SLR(\d+):\s*$',part,flags=re.M);need(slices[1::2]==['0','1','2'],'wrong SLR region inventory');dims={}
    order=('North','East','South','West');classes=('Global','Long','Short')
    for name,txt in zip(('device','SLR0','SLR1','SLR2'),slices[::2]):
        rows=re.findall(r'^\|\s*(North|East|South|West)\|\s*([0-9]+x[0-9]+)\|\s*([0-9]+x[0-9]+)\|\s*([0-9]+x[0-9]+)\|$',txt,re.M);need(len(rows)==4 and {r[0] for r in rows}==set(order),'missing direction in congestion table');dims[name]={d:dict(zip(classes,vals)) for d,*vals in rows}
    for j,d in enumerate(order):
        for k in classes:
            n=2**rda[k][j];need(dims['device'][d][k]==f'{n}x{n}','native region size and serialized level disagree')
    return dims


def dcache_ownership(kit):
    r=doc('timing-pair');need(digest(kit/'CANDIDATE.sha256')==r['candidate_sha256'],'different source for the duplicated D-cache');seal=S['S']['SEALS'](kit)
    def raw(path):
        p=kit/path;need(seal[path]==digest(p),'source identity mismatch');return '\n'.join(l.partition('//')[0].rstrip() for l in p.read_text().splitlines())
    parent=raw('rtl/BoomDuplicatedDataArray.sv');dcache=raw('rtl/BoomNonBlockingDCache.sv');single(r'^  BoomDuplicatedDataArray (data) \(',dcache)
    for way in range(8):
        for lane in (0,1):
            n=f'array_{way}_{lane}';b=single(r'^  '+n+' '+n+r' \(([\s\S]+?)^  \);',parent)
            def conn(port):return single(r'^\s*\.'+port+r'\s*\(([^\n]+?)\),?\s*$',b)
            need(conn('R0_addr')==f'io_read_{lane}_bits_addr[11:4]' and conn('R0_en')==f'io_read_{lane}_bits_way_en[{way}] & io_read_{lane}_valid' and conn('R0_data')=='_'+n+'_R0_data','wrong read channel or way');need(conn('W0_addr')=='io_write_bits_addr[11:4]' and conn('W0_data')=='io_write_bits_data','different write connection');w=raw('rtl/'+n+'.sv');single(r'^  array_0_0_ext (array_0_0_ext) \(',w);need(all(single(r'^\s*\.'+x+r'\s*\((\w+)\),?\s*$',w)==x for x in ('R0_addr','R0_en','R0_data','R0_clk','W0_data','W0_mask')),'changed RAM wrapper')
    mem,=[k for k in seal if k.endswith('.top.mems.v')];ext=single(r'^module array_0_0_ext\(([\s\S]+?)^endmodule',raw(mem));need('output [127:0] R0_data' in re.sub(r' +',' ',ext) and all(re.search(r'^  split_array_0_0_ext mem_0_'+str(i)+r' \(',ext,re.M) for i in (0,1)) and all(f'wire [63:0] R0_data_0_{i} = mem_0_{i}_R0_data;' in ext for i in (0,1)),'wrong 128-bit aggregate memory');need('assign R0_data = {R0_data_0_1,R0_data_0_0};' in ext and all(f'assign mem_0_{i}_W0_data = W0_data[{64*i+63}:{64*i}];' in ext and f'assign mem_0_{i}_W0_mask = W0_mask[{i}];' in ext for i in (0,1)),'changed split-memory half order');return dict(read_ports=2,ways_per_read_port=8,bits_per_way_per_port=128,shared_write_data=True,source_sha256={k:seal[k] for k in ('rtl/BoomNonBlockingDCache.sv','rtl/BoomDuplicatedDataArray.sv',mem)})

def placement(dcp,log,reference=False):
    dcp=dcp.resolve(strict=True);log=log.resolve(strict=True);run=dcp.parent.parent
    need(dcp.name=='placed_before_physopt.dcp' and dcp.parent.name=='obj','not the pre-physopt boundary')
    label=('RESUME_SAVED ' if reference else 'PAIR_SAVED=')+dcp.name;raw=log.read_bytes();end=re.search(rb'(?m)^'+re.escape(label.encode())+rb'\r?\n',raw);need(end,'placement has not been saved by this driver');prefix=raw[:end.end()];text=prefix.decode(errors='replace').replace('\r\n','\n');lines=text.splitlines();context=single(r'^# Command line\s+: (.*)$',text);proc=single(r'^# Process ID\s+: (\d+)\s*$',text)
    if reference:
        prior=doc('interrupted-place');parent=single(r'^Command: open_checkpoint (.*)$',text);need(digest(Path(parent))==prior['opt_sha256'] and lines.count('RESUME_VERIFIED_RECOVERY_OPT_DCP')==1 and 'resume-mega-recovery-opt.tcl' in context,'different reference run');begin='RESUME_STAGE=place'; original=doc('saved-placement')['checkpoint_sha256']
    else:
        prior=doc('timing-synthesis');parent=dcp.parent/'post_opt.dcp';need(digest(parent)==prior['optimized_dcp_sha256'] and digest(dcp.parent/'post_synth.dcp')==prior['synthesis_dcp_sha256'],'wrong synthesis or opt lineage');begin='VCU118_STAGE=place';m=re.search(rb'(?m)^VCU118_STAGE=place\r?\n',prefix);need(m and sha256(prefix[:m.end()]).hexdigest()==prior['post_opt_log_prefix_sha256'],'different full-device build');original=None
    need('Vivado v2024.2 (64-bit)' in text and 'SW Build 5239630' in text and not re.search(r'^ERROR:',text,re.M) and portable(single(r'^# Log file\s+: (.*)$',text))==portable(log),'foreign log or tool error')
    tail=text.split('\n'+begin+'\n');need(len(tail)==2,'different stage transition');portion=tail[1];after=portion.splitlines();steps=[s for s in after if re.match(r'^Command: (?:place_design|opt_design|power_opt_design|phys_opt_design|route_design|open_checkpoint)(?: |$)',s)];need(steps==['Command: place_design -directive Explore'],'unexpected physical actions before capture')
    # The 30-746 snapshot is emitted BEFORE the final replication and cleanup.
    post_timing=single(r'^Phase 4\.1\.1\.3 Post Placement Timing Optimization\n([\s\S]+?)^Phase 4\.1\.1\.3 Post Placement Timing Optimization \| Checksum: [0-9a-f]+$',portion)
    placed=single(r'^INFO: \[Place 30-746\] Post Placement Timing Summary WNS=(-?[\d.]+)\.',post_timing)
    events=['Phase 4.1.1.3 Post Placement Timing Optimization','Phase 4.1.1.4 Replication','Phase 4.4 Final Placement Cleanup','place_design completed successfully'];need(all(after.count(s)==1 for s in events) and [after.index(s) for s in events]==sorted(after.index(s) for s in events),'log snapshot is not followed by final placement')
    generated="INFO: [Common 17-1381] The checkpoint '"+dcp.as_posix()+"' has been generated.";wanted=[steps[0],'place_design completed successfully',generated,label];need(all(after.count(x)==1 for x in wanted) and [after.index(x) for x in wanted]==sorted(after.index(x) for x in wanted),'bad physical capture order')
    with ZipFile(dcp) as z:
        need(z.testzip() is None and len(set(z.namelist()))==len(z.namelist()),'incomplete checkpoint');x=ET.fromstring(z.read('dcp.xml'));need([x.find(n).get('Name') for n in ('Top','Part','OutOfContext','BUILD_NUMBER')]==[TOP,'xcvu9p-flga2104-2L-e','0','5239630'],'wrong scope or part'); fs={o.get('Type'):o.get('Name') for o in x.findall('File')};need(all(z.getinfo(fs[k]).file_size>0 for k in ('EDIF','PHYSDB_PLACE','XDC','JSON_RDA')),'empty physical database');r=json.loads(z.read(fs['JSON_RDA']));hdr=r['Report Information'];need(hdr['Design']==TOP and hdr['Design State']=='Fully Placed' and hdr['Device']=='xcvu9p','not fully placed')
        qp=single(r' -json (.+)$',hdr['Command']);need(portable(qp).startswith(portable(run/'.Xil')+'/vivado-'+proc+'-') and Path(qp).name==TOP+'_rda.json','embedded QoR report belongs to another run')
        hist=r['Design QoR Summary'];need([(t['Task Name'],t['Directives']) for t in hist]==[('synth_design',''),('opt_design','Explore'),('place_design','Explore')] and all(t['Number of threads']=='2' for t in hist),'different placement sequence or settings');row=hist[-1];wns=row['WNS(ns)'];tns=row['TNS(ns)'];need(all(D(v).is_finite() for v in (wns,tns,placed)) and ((D(wns)<0 and D(tns)<=D(wns)) or (D(wns)>=0 and D(tns)==0)),'invalid checkpoint setup metrics');cong={k:[int(n) for n in row[k+' Cong Level N-E-S-W'].split()] for k in ('Global','Long','Short')};need(all(len(ns)==4 and all(0<=n<=8 for n in ns) for ns in cong.values()),'bad congestion entry')
    key=digest(dcp);need(original is None or key==original,'wrong reference DCP')
    return dict(checkpoint_sha256=key,boundary_log_prefix_sha256=sha256(prefix).hexdigest(),part='xcvu9p-flga2104-2L-e',stage='Fully Placed, before explicit phys_opt_design',directive='Explore',threads=2,log_phase_4_1_1_3_wns_ns=placed,embedded_placement_wns_ns=wns,same_run_phase_4_1_1_3_to_saved_delta_ns=format(D(wns)-D(placed),'.3f'),embedded_placement_tns_ns=tns,embedded_placement_whs_ns=row['WHS(ns)'] or None,embedded_placement_ths_ns=row['THS(ns)'] or None,embedded_runtime_minutes=int(row['Runtime(mins)']),embedded_congestion_N_E_S_W=cong,estimated_congestion_regions=region_sizes(portion,cong),global_placement_physical_actions=physical_actions(portion,reference))


def compare(ref,oldlog,candidate,newlog,kit):
    a=placement(ref,oldlog,True);b=placement(candidate,newlog,False);need(a['checkpoint_sha256']!=b['checkpoint_sha256'],'identical designs in placement comparison');return dict(scope='Whole-device placement estimates from each run’s own QoR record, same part, 175 MHz CPU target and placement strategy. No routed timing, endpoint matching, CDC signoff, hardware or CoreMark result.',candidate_kit_sha256=doc('timing-pair')['candidate_sha256'],reference_kit_sha256=doc('timing-pair')['base_sha256'],reference=a,candidate=b,dcache_source_binding=dcache_ownership(kit.resolve(strict=True)),placement_wns_delta_ns=format(D(b['embedded_placement_wns_ns'])-D(a['embedded_placement_wns_ns']),'.3f'),placement_tns_delta_ns=format(D(b['embedded_placement_tns_ns'])-D(a['embedded_placement_tns_ns']),'.3f'))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('reference_dcp','reference_log','candidate_dcp','candidate_log','kit'):p.add_argument(k,type=Path)
    a=p.parse_args();print(json.dumps(compare(*vars(a).values()),indent=2))
