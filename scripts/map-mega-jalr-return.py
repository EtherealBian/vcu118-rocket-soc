#!/usr/bin/env python3
"""Small target-return + prediction cut when the full four-ALU consumer mapping cannot be admitted."""
import argparse
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess

HERE=Path(__file__).resolve().parent;T=runpy.run_path(str(HERE/'test-mega-jalr-predicate-clocked.py'));V=T['V'];A=V['A'];X=V['X'];S=V['S'];need,h=V['need'],V['h']

def mapped(m):
    p=m['ports'];ff={};drv={};kinds=Counter();inputs={b for v in p.values() if v['direction']=='input' for b in v['bits']}
    for cell in m['cells'].values():
        n=cell['type'];c=cell['connections'];kinds[n]+=1
        if n=='FDRE':need(c['C']==p['clock']['bits'] and c['R']==['0'] and c['CE']==['1'] and c['Q'][0] not in ff,'wrong target register');ff[c['Q'][0]]=c['D'][0];continue
        need(re.fullmatch('LUT[1-6]|MUXF[789]|INV|XORCY|MUXCY',n),'unexpected primitive '+n);o=[v for k,bs in c.items() if cell['port_directions'][k]=='output' for v in bs];need(len(o)==1 and o[0] not in drv,'multiple drivers');drv[o[0]]=[v for k,bs in c.items() if cell['port_directions'][k]=='input' for v in bs]
    q1=p['return1']['bits'];q2=p['return2']['bits'];need(len(q1)==len(q2)==40 and q1[0]==q2[0]=='0' and len(set(q1[1:]+q2[1:]))==len(ff)==78 and [ff[b] for b in q2[1:]]==q1[1:],'target captures changed');actual=[ff[b] for b in q1[1:]];ends={'prediction_miss':p['io_brinfo_mispredict']['bits'],'target1_D':actual,'target_high_D':[actual[-1]],'target_low_D':actual[:-1],'second_capture_D':[ff[b] for b in q2[1:]]};groups={'rs1':p['io_req_bits_rs1_data']['bits'],'rs2':p['io_req_bits_rs2_data']['bits'],'predicted_address':p['io_get_ftq_pc_next_pc']['bits'],'immediate':p['io_req_bits_uop_imm_packed']['bits']+p['io_req_bits_uop_ctrl_imm_sel']['bits'],'all_inputs_except_clock':list(inputs-set(p['clock']['bits'])),'first_target_q':q1[1:]};depths={}
    for g,bits in groups.items():
        roots=set(bits)
        @lru_cache(None)
        def depth(b):
            if b in roots:return 0
            if b in ('0','1') or b in inputs or b in ff:return -10000
            need(b in drv,'floating primitive pin');return 1+max(depth(a) for a in drv[b])
        ds={k:max(map(depth,bs)) for k,bs in ends.items()};depths[g]={k:v if v>=0 else None for k,v in ds.items()}
    need(depths['predicted_address']['target1_D'] is None and depths['first_target_q']['second_capture_D']==0,'predicted address affected the delivered target or a stage disappeared');return dict(cells=dict(sorted(kinds.items())),primitive_depth=depths)

def run(kit,proof,out,y,review=False):
    ref=json.loads((proof/'result.json').read_bytes());need(h((kit/'CANDIDATE.sha256').read_bytes())==ref['segmented_kit_sha256'] and ref['formals']['general_signed_high_and_predicate']=='proved' and (out.is_dir() if review else not out.exists()) and all(out!=p and out not in p.parents and p not in out.parents for p in (kit,proof)),'bad proof or output');
    if not review:out.mkdir(mode=0o700)
    sealed={k:v for v,k in (line.split('  ',1) for line in (kit/'CANDIDATE.sha256').read_text().splitlines())};
    def leaf(n):
        p='rtl/'+n+'.sv';raw=(kit/p).read_bytes();need(h(raw)==sealed[p],'changed source '+n);return raw.decode()
    base=leaf('ALUUnit');pipe=T['target_pipe'](leaf('BoomCore'),leaf('ALUExeUnit_2'),base);tool=X['doc']('b1-segmented-arithmetic'); abc=Path(shutil.which('berkeley-abc')).resolve(strict=True);need(h(y.read_bytes())==tool['yosys_sha256'] and h(abc.read_bytes())==tool['abc_sha256'],'changed mapper');res={};cuts={}
    for n in V['CASES']:
        src=V['derive'](base,n);need(h(src.encode())==ref['derived_alu_sha256'][n],'different candidate');mod,inputs=A['alu'](src,0,returned=True);outputs={k:A['sig'](src,k,'output') for k in A['OUT']};ports=[A['decl']('input',k,w) for k,w in inputs.items()]+['input clock','output [39:0] return1','output [39:0] return2']+[A['decl']('output',k,w) for k,w in outputs.items()];params={k:k for k in (*inputs,*outputs)};params['io_brinfo_jalr_target']='actual';top='module top('+', '.join(ports)+');\nwire [39:0] actual;\n'+A['inst']('alu_core_0','alu',params)+'\npipe real_returns(clock,actual,return1,return2);\nendmodule\n';v=mod+pipe+top;cuts[n]=h(v.encode());cmd=f'read_verilog -noautowire {n}.v; hierarchy -check -top top; synth_xilinx -family xcup -nobram -nodram -flatten -top top; check -assert; write_json {n}.json\n'
        if review:need((out/(n+'.v')).read_bytes()==v.encode() and (out/(n+'.ys')).read_bytes()==cmd.encode(),'source or commands changed')
        else:
            (out/(n+'.v')).write_bytes(v.encode());(out/(n+'.ys')).write_bytes(cmd.encode())
            with (out/(n+'.log')).open('xb') as f:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=110)
        log=(out/(n+'.log')).read_text();net=json.loads((out/(n+'.json')).read_bytes());need(log.count('Running ABC command: berkeley-abc -s -f')==1 and 'found and reported 0 problems.' in log and 'Executing JSON backend' in log and 'ERROR:' not in log and 'Yosys 0.9' in net['creator'],'wrong mapper or unfinished run');m=net['modules']['top'];res[n]=mapped(m)
        if review and n=='both':
            def reject(message):
                try:mapped(m)
                except ValueError as e:need(str(e)==message,'unexpected negative rejection')
                else:raise ValueError('accepted damaged measurement')
            q=m['ports']['return2']['bits'];q[1],q[2]=q[2],q[1];reject('target captures changed');q[1],q[2]=q[2],q[1]
            ff,=[v for v in m['cells'].values() if v['type']=='FDRE' and v['connections']['Q']==[m['ports']['return1']['bits'][39]]];d=ff['connections']['D'];ff['connections']['D']=[m['ports']['io_get_ftq_pc_next_pc']['bits'][39]];reject('predicted address affected the delivered target or a stage disappeared');ff['connections']['D']=d;need(mapped(m)==res[n],'fixture restoration failed')
    return dict(scope='Only the lane-0 execution JALR/prediction cone with both real BoomCore address captures. B1 producer and D-cache/LSU excluded. Structural xcup depths, not ns.',segmented_kit_sha256=ref['segmented_kit_sha256'],proof_sha256=h((proof/'result.json').read_bytes()),capture_cut_sha256=h(pipe.encode()),cut_sha256=cuts,mapper_options="xcup -nobram -nodram; same for every memory-free case",mapping=res)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','proof','out','yosys'):p.add_argument(n,type=Path)
    p.add_argument('--review',action='store_true');a=p.parse_args();r=run(a.kit.resolve(strict=True),a.proof.resolve(strict=True),a.out.resolve(),a.yosys.resolve(strict=True),a.review)
    if a.review:need(r==json.loads((a.out/'result.json').read_bytes()),'native local result did not reproduce')
    else:(a.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode())
    print([(k,v['primitive_depth']['rs1']) for k,v in r['mapping'].items()])
