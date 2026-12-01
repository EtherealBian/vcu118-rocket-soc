#!/usr/bin/env python3
"""Map one independent data column, keeping all 128 addresses and 6R/4W, to check the retiming tradeoff."""
import argparse
from collections import Counter
from functools import lru_cache
from pathlib import Path
import json,re,runpy,shutil,subprocess

HERE=Path(__file__).resolve().parent;F=runpy.run_path(str(HERE/'test-mega-fp-writeback-retime.py'));need,h=F['need'],F['h']

def measure(m):
    p=m['ports'];roots={b for v in p.values() if v['direction']=='input' for b in v['bits']};gates={};ff={};counts=Counter();loads=Counter()
    clk=p['W0_clk']['bits']
    for c in m['cells'].values():
        t=c['type'];v=c['connections'];io=c['port_directions'];counts[t]+=1
        for n,bs in v.items():
            if io[n]=='input':loads.update(b for b in bs if isinstance(b,int))
        if t.startswith('FD'):
            need(t=='FDRE' and v['C']==clk,'unexpected register type/clock');b=v['Q'][0];need(b not in ff and b not in gates,'multiple FF drivers');ff[b]=[j for n in ('D','CE','R') for j in v[n] if isinstance(j,int)];continue
        need(re.fullmatch('LUT[1-6]|MUXF[789]|INV',t),'unexpected primitive '+t);o=[b for n,bs in v.items() if io[n]=='output' for b in bs];need(len(o)==1 and o[0] not in gates and o[0] not in ff,'unknown gate driver');gates[o[0]]=[b for n,bs in v.items() if io[n]=='input' for b in bs]
    w0=p['W0_en']['bits'];need(len(w0)==1 and isinstance(w0[0],int),'missing real writer input');groups=dict(late_valid=w0,late_address=p['W0_addr']['bits'],late_data=p['W0_data']['bits'],other_writer_inputs=[b for n,z in p.items() if re.fullmatch(r'W[1-3]_(en|addr|data)',n) for b in z['bits']],read_addresses=[b for n,z in p.items() if re.fullmatch(r'R[0-5]_addr',n) for b in z['bits']],all_state=list(ff));ends={'FF_data_or_control':[b for bs in ff.values() for b in bs],'six_async_read_ports':[p[f'R{i}_data']['bits'][0] for i in range(6)]};rows={}
    for k,bits in groups.items():
        start=set(bits)
        @lru_cache(None)
        def depth(b):
            if b in start:return 0
            if b in roots or b in ff or b in ('0','1'):return -10000
            need(b in gates,'unresolved source');return 1+max(depth(v) for v in gates[b])
        rows[k]={}
        for n,target in ends.items():
            d=max(depth(b) for b in target);rows[k][n]=None if d<0 else d
        reach=sum(any(depth(b)>=0 for b in bs) for bs in ff.values());rows[k]['reachable_capture_FFs']=reach
    return dict(primitives=dict(sorted(counts.items())),direct_uses_W0_en=loads[w0[0]],max_levels=rows)

def run(kit,proof,out,y):
    rec=json.loads((proof/'result.json').read_bytes());src=F['inputs'](kit);a=src[F['LEAF']];b=F['derive'](a);need(h(b.encode())==rec['derived_leaf_sha256'] and rec['proofs']['candidate']['step']=='equivalent' and h(a.encode())==rec['source_sha256'][F['LEAF']],'different verified leaf');env=json.loads((HERE.parent/'docs/perf-mega175-deferred-busy.json').read_bytes());abc=Path(shutil.which('berkeley-abc')).resolve(strict=True);need(h(y.read_bytes())==env['yosys_sha256'] and h(abc.read_bytes())==env['abc_sha256'],'wrong mapper');need(not out.exists() and all(out!=v and out not in v.parents and v not in out.parents for v in (kit,proof)),'fresh isolated output');out.mkdir();results={};ids={}
    for n,s in [('original',a),('pending',b)]:
        # Only the full word width changes, never the address/enable or port priority.
        s=s.replace('[64:0]','[0:0]').replace("65'bx","1'bx");need('[0:127]' in s and len(re.findall(r'input\s+\[6:0\]\s+[RW]\d+_addr,',s))==10,'changed address geometry');ids[n]=h(s.encode());(out/(n+'.sv')).write_bytes(s.encode());script=f'read_verilog -sv -DSYNTHESIS -noautowire {n}.sv; hierarchy -check -top {F["LEAF"]}; synth_xilinx -family xcup -nobram -nodram -flatten -top {F["LEAF"]}; check -assert; write_json {n}.json\n';(out/(n+'.ys')).write_bytes(script.encode());
        with (out/(n+'.log')).open('xb') as f:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=f,stderr=subprocess.STDOUT,timeout=120,check=True)
        text=(out/(n+'.log')).read_text();need('Executing JSON backend' in text and text.count('Running ABC command: berkeley-abc -s -f')==1 and 'found and reported 0 problems' in text,'incomplete technology map');results[n]=measure(json.loads((out/(n+'.json')).read_bytes())['modules'][F['LEAF']])
    x=results['pending'];need(x['max_levels']['late_valid']['FF_data_or_control']==0 and x['max_levels']['late_valid']['reachable_capture_FFs']==1 and x['direct_uses_W0_en']==1 and x['max_levels']['late_valid']['six_async_read_ports'] is None,'W0 valid not isolated');return dict(scope='Single-bit column of a 128-word 6R/4W register file, XCUP logic/FF mapping. Logical depth and pin uses only, not the 65-bit footprint, physical fanout, WNS or CoreMark.',source_proof_sha256=h((proof/'result.json').read_bytes()),yosys_sha256=env['yosys_sha256'],abc_sha256=env['abc_sha256'],column_source_sha256=ids,cases=results)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','proof','out','yosys'):a.add_argument(n,type=Path)
    p=a.parse_args();r=run(*(v.resolve() for v in (p.kit,p.proof,p.out,p.yosys)));(p.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['cases']))
