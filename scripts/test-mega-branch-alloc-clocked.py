#!/usr/bin/env python3
"""Clock full-width production branch-allocation modules against a separate 20 x 128 model."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import subprocess

HERE=Path(__file__).resolve().parent
F=runpy.run_path(str(HERE/'test-mega-branch-alloc-overlay.py'));need=F['need'];one=F['one']

def bench(src,top):
    header=src.split('module '+top+'(',1)[1].split(');',1)[0];ports=re.findall(r'^  (input|output)\s+(?:\[(\d+):0\]\s*)?(\w+)\s*,?\s*(?://.*)?$',header,re.M);need(len(ports)==len(re.findall(r'^  (?:input|output)\s',header,re.M)), 'incomplete module interface');ins=[(n,w) for d,w,n in ports if d=='input'];outs=[(n,w) for d,w,n in ports if d=='output'];need(len(outs)==8 and len(ins)==25,'unexpected full-width port counts');types=['stock','overlay','indexed','predecoded','factored','bad'];inst=['g','a','b','c','f','z'];
    rows=['`timescale 1ns/1ps','module tb;', 'integer t,j,i,u,first,matched,idx,pidx,cnt,collisions=0,aliased=0,empty_youngest=0,kill_realloc=0,known_bad=0,checks=0,req_addresses=0;','reg [31:0] rng=32\'h9382716b; task step; begin rng=rng^(rng<<13); rng=rng^(rng>>17);rng=rng^(rng<<5); end endtask','reg [127:0] shadow[0:19], nx[0:19], recovered, word, addr_seen=0;reg [19:0] lane_tags[0:3];reg [31:0] all_read_tags=0;']
    for n,w in ins:rows.append('reg '+(f'[{w}:0] ' if w else '')+n+';')
    for n,unit in zip(inst,types):
        for t,w in outs:rows.append('wire '+(f'[{w}:0] ' if w else '')+n+'_'+t+';')
        ps=[f'.{t}({t})' for t,w in ins]+[f'.{t}({n}_{t})' for t,w in outs];rows.append(f'trial_{unit} {n}('+', '.join(ps)+');')
        rows.append(f'wire [2559:0] rows_{n} = {{'+', '.join(f'{n}.br_alloc_lists_{b}' for b in reversed(F['ROWS']))+'};');rows.append(f'wire [31:0] outs_{n} = {{'+', '.join(n+'_'+k for k,w in outs)+'};')
    rows += ['wire [27:0] addrs={'+', '.join(f'g_io_alloc_pregs_{i}_bits' for i in reversed(F['LANES']))+'};','wire [3:0] request={'+', '.join(f'io_reqs_{i}' for i in reversed(F['LANES']))+'};','wire [3:0] val={'+', '.join(f'io_ren_br_tags_{i}_valid' for i in reversed(F['LANES']))+'};','wire [19:0] tags={'+', '.join(f'io_ren_br_tags_{i}_bits' for i in reversed(F['LANES']))+'};']
    rows += ['task check_now; integer q;reg[127:0] rec;begin','rec=io_brupdate_b2_mispredict ? shadow[(io_brupdate_b2_uop_br_tag<20)?io_brupdate_b2_uop_br_tag:0] : 0;','if ((^outs_g)===1\'bx || (^g.free_list)===1\'bx) $fatal(1,"unknown golden visible state at %0d",t);', 'for(q=0;q<20;q=q+1) begin','if ((^shadow[q])===1\'bx || '+ ' || '.join(f'rows_{n}[128*q +: 128] !== shadow[q]' for n in inst[:-1])+') $fatal(1,"row mismatch %0d %0d",t,q);end', 'if ('+' || '.join(f'{n}.br_deallocs !== rec' for n in inst[:-1])+') $fatal(1,"recovery mismatch %0d",t);', 'if ('+' || '.join(f'outs_{n} !== outs_g || {n}.free_list !== g.free_list' for n in inst[1:-1])+') $fatal(1,"allocator ports or physical free set disagree %0d",t);', 'if ((^z.br_deallocs)!==1\'bx && z.br_deallocs!=rec) known_bad=known_bad+1;checks=checks+1;end endtask']
    rows.append('initial begin');rows += [k+"=0;" for k,w in ins];rows += ['for(i=0;i<4;i=i+1) lane_tags[i]=0;', 'for(i=0;i<20;i=i+1) begin step;shadow[i][31:0]=rng;step;shadow[i][63:32]=rng;step;shadow[i][95:64]=rng;step;shadow[i][127:96]=rng;end']
    for tag,n in enumerate(inst):
        rows+= [f'{n}.free_list=~128\'h1;'];
        for i in F['LANES']:
            suffix='_'+str(i) if i else '';rows += [f'{n}.r_valid{suffix}=0;',f'{n}.{F["sel"](i)}={7+i};'];
            if n not in ('g','f'):rows += [f'{n}.vcu_valid_{i}=0;',f'{n}.vcu_req_{i}=0;']
        for i in F['ROWS']:rows.append((f'{n}.br_alloc_lists_{i}' if n in ('g','f') else f'{n}.vcu_base_{i}')+f'=shadow[{i}];')
    rows += ['for(t=0;t<3200;t=t+1) begin','reset=(t<2||t==1001||t==2111);io_debug_pipeline_empty=0;step;io_brupdate_b2_uop_br_tag=(t<1024)? t%32:rng[4:0];io_brupdate_b2_mispredict=(t>=50 && t%7!=3);']
    for i in F['LANES']:
        rows += [f'step;io_dealloc_pregs_{i}_bits=(t<1024)? (t*4+{i})%128:rng[6:0];io_dealloc_pregs_{i}_valid=(t>=50) && ((t<1024)||rng[7]);',f'step;io_reqs_{i}=(t<2)?0:((t<1024)?1:rng[4]);',f'step;io_ren_br_tags_{i}_bits=(t<512)? (t/4)%32 : ((t%13==0)? (t/13)%20:rng[4:0]);io_ren_br_tags_{i}_valid=(t<512)?(t%4=={i}):((t%13==0)||rng[9]);']
    rows += ['#2;check_now;idx=io_brupdate_b2_uop_br_tag<20?io_brupdate_b2_uop_br_tag:0; recovered=io_brupdate_b2_mispredict?shadow[idx]:0;', 'if(io_brupdate_b2_mispredict) begin all_read_tags[io_brupdate_b2_uop_br_tag]=1; if(io_brupdate_b2_uop_br_tag>=20 && recovered!=0)aliased=aliased+1;end', 'for(i=0;i<4;i=i+1)begin if(val[i] && tags[5*i+:5]<20)lane_tags[i][tags[5*i+:5]]=1; if(request[i])begin pidx=addrs[7*i+:7];addr_seen[pidx]=1;if(recovered[pidx])kill_realloc=kill_realloc+1;end end', 'for(j=0;j<20;j=j+1)begin first=4;matched=0;for(i=0;i<4;i=i+1)if(val[i] && tags[5*i+:5]==j) begin if(first==4) first=i;matched=matched+1;end','if(matched>1)collisions=collisions+1;if(first==3 && shadow[j]!=0)empty_youngest=empty_youngest+1;','word=(first==4)?shadow[j] & ~recovered:128\'h0;for(i=0;i<4;i=i+1)if(request[i] && (first==4||i>first)) word[addrs[7*i+:7]]=1;nx[j]=word;end', 'clock=1;#2;for(j=0;j<20;j=j+1)shadow[j]=nx[j];check_now;clock=0;#2;end', 'for(i=0;i<128;i=i+1)if(addr_seen[i]) req_addresses=req_addresses+1;for(i=0;i<4;i=i+1)if(!(&lane_tags[i])) $fatal(1,"missing tag coverage");', 'if (!(&all_read_tags)||checks!=6400||collisions<100||aliased<20||empty_youngest<50||kill_realloc<20||known_bad<20||req_addresses<120) $fatal(1,"insufficient coverage %0d %0d %0d %0d %0d %0d",collisions,aliased,empty_youngest,kill_realloc,known_bad,req_addresses);', '$display("ALLOC_FULL checks=%0d collisions=%0d aliases=%0d lane3_clears=%0d recovered_allocs=%0d bad_differences=%0d distinct_pdst=%0d",checks,collisions,aliased,empty_youngest,kill_realloc,known_bad,req_addresses);$finish;end endmodule','']
    return '\n'.join(rows)

def run(kit,proof,ivroot,out):
    r=json.loads((proof/'result.json').read_bytes());need(F['h']((kit/'CANDIDATE.sha256').read_bytes())==r['physical_base_sha256']==F['BASE'],'wrong proven kit');need(not out.exists() and all(out!=p and out not in p.parents and p not in out.parents for p in (kit,proof,ivroot)),'need fresh disjoint folder');out.mkdir(mode=0o700)
    usr=ivroot/'usr';iv=usr/'bin/iverilog';vp=usr/'bin/vvp';lib=usr/'lib/x86_64-linux-gnu/ivl';results={}
    for top in F['MODULES']:
        w=out/top;w.mkdir();raw=(kit/'rtl'/(top+'.sv')).read_bytes().decode();stock=raw;overlay=F['derive'](raw,False);indexed=F['derive'](raw,True);pre=F['predecode'](overlay);bad=one(indexed,"? io_brupdate_b2_uop_br_tag : 5'd0;","? io_brupdate_b2_uop_br_tag : 5'd1;");files=[]
        for label,src in [('stock',stock),('factored',F['factored'](raw)),('overlay',overlay),('indexed',indexed),('predecoded',pre),('bad',bad)]:
            if label!='bad':need(F['h'](src.encode())==r['production_derived_sha256'][label][top] and (proof/(label+'-'+top+'.sv')).read_bytes()==src.encode(),'not the proven parent text')
            f=label+'.sv';files.append(f);(w/f).write_bytes(one(src,'module '+top+'(','module trial_'+label+'(').encode())
        fixture=bench(stock,top);(w/'tb.sv').write_bytes(fixture.encode());
        for n,cmd in [('compile',[iv,'-B',lib,'-g2012','-DSYNTHESIS','-s','tb','-o','m.vvp',*files,'tb.sv']),('simulate',[vp,'-M',lib,'m.vvp'])]:
            with (w/(n+'.log')).open('xb') as f:subprocess.run(cmd,cwd=w,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=180)
        text=(w/'simulate.log').read_text();m=re.findall(r'^ALLOC_FULL checks=(\d+) collisions=(\d+) aliases=(\d+) lane3_clears=(\d+) recovered_allocs=(\d+) bad_differences=(\d+) distinct_pdst=(\d+)$',text,re.M);need(len(m)==1,'missing full-width verdict');results[top]=dict(zip(('checks','colliding_branch_rows','nonzero_invalid_tag_recoveries','youngest_clears_nonempty_row','allocs_in_recovered_set','known_wrong_alias_differences','requested_pdst_values'),map(int,m[0])));results[top]['fixture_sha256']=F['h'](fixture.encode())
    return dict(scope='Full production integer and floating point free-list modules; seeded related states, no force after initialization, 3200 clocks per module; artificial dispatch/recovery inputs, no board timing or full-chip throughput.',formal_result_sha256=F['h']((proof/'result.json').read_bytes()),core_kit_sha256=F['BASE'],cases=results,iverilog_sha256=F['h'](iv.read_bytes()),vvp_sha256=F['h'](vp.read_bytes()))

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','proof','iverilog_root','out'):a.add_argument(n,type=Path)
    p=a.parse_args();r=run(p.kit.resolve(strict=True),p.proof.resolve(strict=True),p.iverilog_root.resolve(strict=True),p.out.resolve());(p.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['cases']))
