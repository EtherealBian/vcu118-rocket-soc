#!/usr/bin/env python3
"""Exercise branch capture/flush and correlated simulation initialization in unextracted BoomCore parents."""
import argparse
import json
import os
from pathlib import Path
import re
import runpy
import subprocess

HERE=Path(__file__).resolve().parent;X=runpy.run_path(str(HERE/'test-mega-b1-to-lsu.py'));B=X['B'];need,one,h=X['need'],X['one'],X['h']

def fixture():
    rows=['`timescale 1ns/1ps','module tb;reg clock=0,reset=0,flush=0;integer t,i,j,checks=0,cleared=0,mixed=0,invalids=0;reg [19:0] er=0,em=0;reg [27:0] eb=0;reg [31:0] coverage[0:3];reg [31:0] rng=32\'h1ac952e7;task step;begin rng=rng^(rng<<13);rng=rng^(rng>>17);rng=rng^(rng<<5);end endtask','BoomCore d(.clock(clock),.reset(reset));']
    for i in range(4):rows.append(f'reg [4:0] t{i}=0;reg v{i}=0,m{i}=0;')
    observed='{d.io_lsu_brupdate_b1_resolve_mask,d.io_lsu_brupdate_b1_mispredict_mask,'+','.join('d.'+n for i in range(4) for n in B['lane'](i)[1])+'}'
    rows+=['wire [67:0] observed='+observed+';','task check;begin if((^observed)===1\'bx || (^{er,em,eb})===1\'bx)$fatal(1,"unknown on checked B1 boundary"); if(observed!={er,em,eb})begin $display("KNOWN_B1_MISMATCH t=%0d",t);$finish_and_return(2);end checks=checks+1;end endtask','initial begin for(i=0;i<4;i=i+1)coverage[i]=0;force d._rob_io_flush_valid=flush;']
    for i in range(4):
        for n,v in zip(B['lane'](i)[0],(f't{i}',f'v{i}',f'm{i}')):rows.append(f'force d.{n}={v};')
    rows+=['#2;','`ifdef RANDOMIZE_REG_INIT','er=0;em=0;eb=0;']
    for i in range(4):
        t,v,m=['d.'+n for n in B['lane'](i)[1]];rows.append(f'eb[{(3-i)*7}+:7]={{{t},{v},{m}}};if({v}&&{t}<20)begin er[{t}]=1;if({m}) em[{t}]=1;end')
    rows+=['if(em==0)$fatal(1,"degenerate randomized-init sample");check;','`endif','for(t=0;t<1536;t=t+1)begin step;flush=(t<128)?0:((t<384)?t[0]:rng[3]);']
    for i in range(4):rows.append(f'step;t{i}=(t<128)?(t/4):((t<384)?(t%20):rng[4:0]);v{i}=(t<128)?(t%4=={i}):((t<384)?1:rng[6]);m{i}=(t<128)?1:((t<384)?(t%4=={i}):rng[8]);')
    rows+=['#1;if(t!=0)check;er=0;em=0;eb=0;']
    for i in range(4):rows.append(f'eb[{(3-i)*7}+:7]={{t{i},(v{i}&~flush),m{i}}};if(v{i}&&!flush)begin coverage[{i}][t{i}]=1; if(t{i}<20)begin er[t{i}]=1;if(m{i})em[t{i}]=1;end else invalids=invalids+1;end')
    rows+=['if(flush && (v0&m0|v1&m1|v2&m2|v3&m3))cleared=cleared+1;if(!flush && v0 && v1 && t0==t1 && t0<20 && m0!=m1)mixed=mixed+1;clock=1;#1;check;clock=0;#1;end', 'for(i=0;i<4;i=i+1) if(!(&coverage[i]))$fatal(1,"missing tags");if(cleared<100||mixed<20||invalids<100)$fatal(1,"poor stimulus");$display("B1_PARENT cycles=1536 checks=%0d canceled=%0d overlaps=%0d invalid_tags=%0d",checks,cleared,mixed,invalids);$finish;end endmodule',''];return '\n'.join(rows)

def init_projection(src,cut):
    # Arbitrary but shared raw binary INIT; derive all additional simulated
    # initial state from the actual initialization assignments, in source order.
    head,tail=cut.split(');\n',1);decls,upd=tail.split('always @(posedge clock)',1);others=re.findall(r'^reg\s+(?:\[(\d+):0\]\s+)?(\w+);$',decls,re.M);need(others and len(others)==len(re.findall(r'^reg ',decls,re.M)),'missing register declaration');wirepart='\n'.join(l for l in decls.splitlines() if not l.startswith('reg '));assignment=upd.split('\nend\n',1)[1];regular={n for i in range(4) for n in B['lane'](i)[1]};observed=X['only'](r'^assign observed = (\{[^;]+\});',assignment);need(all(n in observed for n in regular),'missing retained raw bits');rows=['module state(input [27:0] raw, output [67:0] observed);'];offset=0;positions={}
    for width,n in others:
        w=int(width or 0)+1
        if n in regular:
            value=f'raw[{offset+w-1}:{offset}]';offset+=w;positions[n]=src.index(X['only']('^        '+n+r' = [^;]+;',src))
        else:
            row=X['only']('^        '+n+r' = ([^;]+);',src);value=row;where=src.index('        '+n+' = '+row+';');tokens=set(re.findall(r'\b[A-Za-z_]\w*',re.sub(r"\d+'[bdh][A-Fa-f\d_]+",'0',row)));need(tokens<=regular and all(v in positions and positions[v]<where for v in tokens),'INIT expression does not use already initialized native fields');
        rows.append('wire '+(f'[{w-1}:0] ' if w>1 else '')+n+' = '+value+';')
    need(offset==28,'raw bit count');return '\n'.join([*rows,wirepart,assignment])

def run(kit,proof,tools,verilator,yosys,out):
    known=json.loads((proof/'result.json').read_bytes());raw=(kit/'CANDIDATE.sha256').read_bytes();need(h(raw)==known['physical_base_sha256'] and not out.exists() and all(out!=p and out not in p.parents and p not in out.parents for p in (kit,proof,tools,verilator,yosys)),'wrong source or output');pins=X['doc']('freelist-clocked');iv=tools/'usr/bin/iverilog';vp=tools/'usr/bin/vvp';lib=tools/'usr/lib/x86_64-linux-gnu/ivl';need(h(iv.read_bytes())==pins['iverilog_sha256'] and h(vp.read_bytes())==pins['vvp_sha256'],'unexpected tools');out.mkdir(mode=0o700);src=(kit/'rtl/BoomCore.sv').read_bytes().decode();need(h(src.encode())==known['derived_core_sha256']['stock'],'wrong parent');children=re.findall(r'^  (\w+) +\w+ \(',src,re.M);need(len(children)==23 and len(set(children))==19,'different direct children');hdr=[]
    for n in sorted(set(children)):
        b=(kit/'rtl'/(n+'.sv')).read_bytes();need((h(b)+'  rtl/'+n+'.sv').encode() in raw.splitlines(),'unsealed stub input');hdr.append(X['only'](r'^module '+n+r'\([\s\S]*?^\);',b.decode())+'\nendmodule\n')
    headers='`timescale 1ns/1ps\n'+'\n'.join(hdr);tb=fixture();(out/'children.sv').write_bytes(headers.encode());(out/'tb.sv').write_bytes(tb.encode());results={}
    lintsrc=('\n'.join(hdr)).encode();(out/'interfaces.sv').write_bytes(lintsrc);ref=X['doc']('branch-mask')['interface_lint'];need(h(verilator.read_bytes())==ref['executable_sha256'] and h(yosys.read_bytes())==known['yosys_sha256'],'different lint/formal tools');env={**os.environ,'VERILATOR_ROOT':str(verilator.parent.parent/'share/verilator'),'LD_LIBRARY_PATH':str(verilator.parent.parent/'lib')};init_proofs={};lint={}
    for n in ('stock','decode','merged_mis','paired_mis','split_jalr','live_flush'):
        role='paired_mis' if n=='live_flush' else n;alt,_=X['proposed'](src,role);need(h(alt.encode())==known['derived_core_sha256'][role] and (proof/(role+'-BoomCore.sv')).read_bytes()==alt.encode(),'not the proven full core text')
        if n=='live_flush':alt=one(alt,' & {20{~vcu_b1grp_flush}};',' & {20{~_rob_io_flush_valid}};')
        (out/(n+'.sv')).write_bytes(alt.encode());results[n]={}
        if n!='live_flush':
            lint[n]={}
            for macro in ('SYNTHESIS','RANDOMIZE_REG_INIT'):
                cmd=[verilator,'--lint-only','-Wno-fatal','-D'+macro,'--top-module','BoomCore',n+'.sv','interfaces.sv'];p=subprocess.run(cmd,cwd=out,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=100);(out/(n+'-'+macro+'-lint.log')).write_bytes(p.stdout);need(p.returncode==0,'full-parent lint failed');ws=[]
                for line in p.stdout.decode().splitlines():
                    if line.startswith('%'):
                        m=re.fullmatch(r'%Warning-(\w+): [^:]+:\d+:\d+: (.+)',line);need(m,'unexpected compiler diagnostic');ws.append(m.groups())
                ws.sort();sig=h(json.dumps(ws,separators=(',',':')).encode());need(sig==ref['modes'][macro]['messages_sha256'],'changed full-parent diagnostics');lint[n][macro]=dict(count=len(ws),messages_sha256=sig)
            parent,regs=X['proposed'](src,role);cut=X['producer'](parent,role,regs);initcode=init_projection(parent,cut);(out/(n+'-init.v')).write_bytes(initcode.encode())
            if n!='stock':
                cmd="read_verilog -noautowire stock-init.v; rename state gold; read_verilog -noautowire "+n+"-init.v; rename state gate; miter -equiv -flatten gold gate cmp; hierarchy -check -top cmp; proc; opt; check -assert; sat -verify -prove trigger 0 cmp\n";(out/(n+'-init.ys')).write_bytes(cmd.encode())
                with (out/(n+'-init.log')).open('xb') as fp:subprocess.run([yosys,'-Q','-T','-s',n+'-init.ys'],cwd=out,stdout=fp,stderr=subprocess.STDOUT,check=True,timeout=80)
                need((out/(n+'-init.log')).read_text().count('SAT proof finished - no model found: SUCCESS!')==1,'unproven initialization');init_proofs[n]=h(initcode.encode())
        mode='synth';tag=n+'-'+mode;cmd=[iv,'-B',lib,'-g2012','-DSYNTHESIS','-s','tb','-o',tag+'.vvp','children.sv',n+'.sv','tb.sv']
        with (out/(tag+'-compile.log')).open('xb') as f:subprocess.run(cmd,cwd=out,stdout=f,stderr=subprocess.STDOUT,timeout=150,check=True)
        p=subprocess.run([vp,'-M',lib,tag+'.vvp'],cwd=out,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=150);(out/(tag+'-sim.log')).write_bytes(p.stdout);s=p.stdout.decode();
        if n=='live_flush':
            m=re.fullmatch(r'KNOWN_B1_MISMATCH t=(\d+)\s*',s);need(p.returncode==2 and m,'wrong live flush bypass did not fail');results[n][mode]={'rejected_at_cycle':int(m[1])}
        else:
            m=re.fullmatch(r'B1_PARENT cycles=1536 checks=(\d+) canceled=(\d+) overlaps=(\d+) invalid_tags=(\d+)\s*',s);need(p.returncode==0 and m and int(m[1])==3071,'incomplete parent simulation: '+s[-160:]);results[n][mode]=dict(zip(('samples','flush_with_miss','mixed_duplicate_tags','out_of_range_valid_tags'),map(int,m.groups())))
    parent,regs=X['proposed'](src,'paired_mis');badinit=one(parent,"        vcu_b1grp_flush = 1'b0;","        vcu_b1grp_flush = 1'b1;");bad=init_projection(badinit,X['producer'](badinit,'paired_mis',regs));(out/'bad-init.v').write_bytes(bad.encode());cmd='read_verilog -noautowire stock-init.v; rename state gold; read_verilog -noautowire bad-init.v; rename state gate; miter -equiv -flatten gold gate cmp; hierarchy -check -top cmp; proc; opt; check -assert; sat -prove trigger 0 cmp\n';(out/'bad-init.ys').write_bytes(cmd.encode());
    with (out/'bad-init.log').open('xb') as fp:subprocess.run([yosys,'-Q','-T','-s','bad-init.ys'],cwd=out,stdout=fp,stderr=subprocess.STDOUT,check=True,timeout=90)
    need((out/'bad-init.log').read_text().count('SAT proof finished - model found: FAIL!')==1,'corrupted simulated INIT not rejected');init_proofs['bad_init']='counterexample'
    return dict(scope='Actual BoomCore parent, child interfaces stubbed, branch-result and ROB flush wires driven. Real capture edges and both public LSU masks plus all 28 regular binary readouts; clocked with SYNTHESIS; actual full-parent lint in synthesis/randomized-init modes, separately checked two-state initialization formulas. Not an executing core, FPGA INIT verification or timing.',base_sha256=known['physical_base_sha256'],connected_result_sha256=h((proof/'result.json').read_bytes()),direct_child_types=19,direct_child_instances=23,fixture_sha256=h(tb.encode()),interfaces_sha256=h(headers.encode()),cases=results,correlated_init_proofs=init_proofs,lint=lint,verilator_sha256=ref['executable_sha256'],iverilog_sha256=pins['iverilog_sha256'],vvp_sha256=pins['vvp_sha256'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','proof','tools','verilator_bin','yosys','out'):p.add_argument(n,type=Path)
    a=p.parse_args();r=run(a.kit.resolve(strict=True),a.proof.resolve(strict=True),a.tools.resolve(strict=True),a.verilator_bin.resolve(strict=True),a.yosys.resolve(strict=True),a.out.resolve());(a.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['cases']))
