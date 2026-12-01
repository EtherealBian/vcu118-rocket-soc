#!/usr/bin/env python3
"""Isolate only FP flat writer W0 behind a registered pending write, with same-cycle read forwarding."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess
from hashlib import sha256

HERE=Path(__file__).resolve().parent;ROOT=HERE.parent
RF=runpy.run_path(str(HERE/'check-mega-regfile.py'));D=runpy.run_path(str(HERE/'derive-mega-regfile.py'))
LEAF='regfile_128x65';FP='FpPipeline';PAR='RegisterFileSynthesizable'

def need(x,s):
    if not x:raise ValueError(s)
def h(b):return sha256(b).hexdigest()
def one(s,a,b):need(s.count(a)==1,'ambiguous source: '+a[:55]);return s.replace(a,b)
def clean(s):return '\n'.join(x.partition('//')[0].strip() for x in s.splitlines())
def instance(s,typ,n):
    hits=re.findall('(?ms)^'+typ+' '+n+r' \((.*?)^\);',clean(s));need(len(hits)==1,'bad instance: '+n);return hits[0]
def pin(s,n):
    r=re.findall(r'^\.'+n+r'\s*\((.*?)\),?\s*$',s,re.M);need(len(r)==1,'bad pin: '+n);return r[0]

def inputs(kit):
    rec=json.loads((ROOT/'docs/perf-mega175-timing-pair.json').read_bytes());manifest=(kit/'CANDIDATE.sha256').read_bytes();need(h(manifest)==rec['candidate_sha256'],'wrong kit');src={}
    for n in (LEAF,PAR,FP,'FPUExeUnit_1'):
        raw=(kit/'rtl'/(n+'.sv')).read_bytes();need((h(raw)+'  rtl/'+n+'.sv').encode() in manifest.splitlines(),'changed '+n);src[n]=raw.decode()
    need(h(src[LEAF].encode())==RF['PROFILES'][1][3],'different RAM semantics');leaf=instance(src[PAR],LEAF,'regfile_ext');dad=instance(src[FP],PAR,'fregfile')
    for i in range(4):
        for key,match in [('en','valid'),('addr','bits_addr'),('data','bits_data')]:need(pin(leaf,f'W{i}_{key}')==f'io_write_ports_{3-i}_{match}','write priority changed')
        need(pin(leaf,f'W{i}_clk')=='clock','different RAM clock')
    for i in range(6):need(pin(leaf,f'R{i}_data')==f'io_read_ports_{5-i}_data','different read ports')
    eu=src['FPUExeUnit_1'];fpue=instance(src[FP],'FPUExeUnit_1','fpu_exe_unit_1');unit=instance(eu,'FPUUnit','FPUUnit')
    need(pin(unit,'io_resp_valid')=='_FPUUnit_io_resp_valid' and pin(fpue,'io_fresp_valid')=='_fpu_exe_unit_1_io_fresp_valid' and 'assign io_fresp_valid = _FPUUnit_io_resp_valid & ~(_FPUUnit_io_resp_valid & _FPUUnit_io_resp_bits_uop_fu_code[9]);' in clean(eu),'wrong producer-qualified FP write response')
    need(pin(dad,'io_write_ports_3_valid')=="_fpu_exe_unit_1_io_fresp_valid & _fpu_exe_unit_1_io_fresp_bits_uop_dst_rtype != 2'h2" and pin(dad,'io_write_ports_3_bits_addr')=='_fpu_exe_unit_1_io_fresp_bits_uop_pdst' and pin(dad,'io_write_ports_3_bits_data')=='_fpu_exe_unit_1_io_fresp_bits_data','wrong execution-unit physical writer');return src

def derive(s):
    anchor='  always @(posedge W0_clk) begin';hit=' | '.join(f'(W{i}_en & (W{i}_addr == W0_addr))' for i in (1,2,3));decl='\n'.join(["  reg pending_valid = 1'b0;",'  reg pending_conflict;', '  reg [6:0] pending_addr;', '  reg [64:0] pending_data;', '  wire forward = pending_valid & ~pending_conflict;','']);s=one(s,anchor,decl+anchor);needle="    if (W0_en & 1'h1)";s=one(s,needle,'    pending_valid <= W0_en;\n    pending_conflict <= '+hit+';\n    pending_addr <= W0_addr;\n    pending_data <= W0_data;\n    if (forward)');s=one(s,'Memory[W0_addr] <= W0_data;', 'Memory[pending_addr] <= pending_data;');
    for i in range(6):
        a=f'R{i}_addr';s=one(s,f'R{i}_en ? Memory[{a}]',f'R{i}_en ? ((forward & (pending_addr == {a})) ? pending_data : Memory[{a}])')
    return s

def projection(full,name,cand):
    # Project the original always block, not a handwritten priority tree. An arbitrary
    # 7-bit address q denotes a word; enabled writes to other addresses preserve it.
    s=clean(full);body=s.split('always @(posedge W0_clk) begin\n')[1].split('\nend')[0];oldbody=body;cnt=0
    for a,value in re.findall(r'Memory\[(\w+)\] <= (\w+);',oldbody):
        body=one(body,'Memory['+a+'] <= '+value+';',f'if ({a} == q) mem <= {value};');cnt+=1
    need(cnt==4 and 'Memory' not in body,'unhandled storage write');lines=['input clock','input [6:0] q']
    for i in range(4):lines+=['input W%d_en'%i,'input [6:0] W%d_addr'%i,'input [64:0] W%d_data'%i]
    for i in range(6):lines+=['input R%d_en'%i,'input [6:0] R%d_addr'%i]
    ports=lines+['output [64:0] val','output [64:0] base','output empty','output [389:0] reads'];out=['module '+name+'('+', '.join(ports)+');','reg [64:0] mem;']
    if cand:
        for key in ['pending_valid','pending_conflict','pending_addr','pending_data','forward']:
            hit=re.findall(r'^(?:reg|wire)\s+(?:\[\d+:0\]\s+)?'+key+r'(?: = [^;]+)?;',s,re.M);need(len(hit)==1,'missing candidate state');
            if key=='pending_valid':need(hit==["reg pending_valid = 1'b0;"],'different initialization');hit=['reg pending_valid;']  # induction must include nonempty prior states
            out+=hit
    out+=['always @(posedge clock) begin',body,'end','assign base = mem;', 'assign empty = '+('~pending_valid;' if cand else "1'b1;")]
    for i in range(6):
        a=f'R{i}_addr';ex=re.findall('^assign R'+str(i)+r'_data = (.+);$',s,re.M);need(len(ex)==1 and ex[0].count(f'Memory[{a}]')==1 and ex[0].endswith(": 65'bx"),'unhandled async read');rhs=ex[0].replace(f'Memory[{a}]','mem');out.append(f'assign reads[{i*65}+:65] = '+rhs+';')
        if i==0:
            value=rhs.split(' ? ',1)[1].rsplit(" : 65'bx",1)[0];out.append('assign val = '+(one(value,a,'q') if cand else value)+';')
    return '\n'.join([*out,'endmodule','']),lines

def miter(gold,alt):
    g,ps=projection(gold,'gold',False);a,ps2=projection(alt,'alt',True);need(ps==ps2,'ports differ');w=[x.split()[-1] for x in ps];rows=[g,a,'module top('+', '.join(ps+['output same','output reads_same','output base_same','output empty','output stable_q','output active_collision'])+');','reg [6:0] old_q;always @(posedge clock) old_q<=q;assign stable_q=(q==old_q);']
    for n in ('g','a'):
        rows+=['wire [64:0] '+n+'v,'+n+'b;wire '+n+'e;wire [389:0] '+n+'r;',( 'gold' if n=='g' else 'alt')+' '+n+'('+', '.join([*w,n+'v',n+'b',n+'e',n+'r'])+');']
    rows+=['assign same=gv==av;assign base_same=gb==ab;assign empty=ae;', 'assign reads_same='+' & '.join(f'(~R{i}_en | (R{i}_addr!=q) | (gr[{65*i}+:65]==ar[{65*i}+:65]))' for i in range(6))+';', 'assign active_collision=W0_en & W3_en & (W0_addr==q) & (W3_addr==q) & (W0_data!=W3_data);','endmodule',''];return '\n'.join(rows)

def run(kit,out,y,ivroot):
    need(not out.exists() and kit not in out.parents and out not in kit.parents,'new disjoint output required');src=inputs(kit);stock=src[LEAF];candidate=derive(stock);out.mkdir();(out/'candidate.sv').write_bytes(candidate.encode());iv=ivroot/'usr/bin/iverilog';vp=ivroot/'usr/bin/vvp';lib=ivroot/'usr/lib/x86_64-linux-gnu/ivl';need(h(iv.read_bytes())==json.loads((ROOT/'docs/perf-mega175-freelist-clocked.json').read_bytes())['iverilog_sha256'] and h(vp.read_bytes())==json.loads((ROOT/'docs/perf-mega175-freelist-clocked.json').read_bytes())['vvp_sha256'] and h(y.read_bytes())==json.loads((ROOT/'docs/perf-mega175-deferred-busy.json').read_bytes())['yosys_sha256'],'wrong verification tools');
    variants={'candidate':candidate,'ignore_collision':one(candidate,'wire forward = pending_valid & ~pending_conflict;', 'wire forward = pending_valid;'),'no_read_forward':one(candidate,'((forward & (pending_addr == R5_addr)) ? pending_data : Memory[R5_addr])','Memory[R5_addr]'),'wrong_address':one(candidate,'pending_addr <= W0_addr;','pending_addr <= W1_addr;')}; results={}
    test=(ROOT/'tests/lvt_regfile_tb.v').read_bytes().decode();tb=one(test,D['DUT'],'derived_wrapper proposed(clk,ra,re,candidate,wa,we,wd);');(out/'tb.v').write_bytes(tb.encode());wrapper=RF['wrapper'](65,6,4);(out/'original.sv').write_bytes(one(stock,'module '+LEAF+'(','module original_rf(').encode());(out/'ref.v').write_bytes(one(wrapper,LEAF+' dut','original_rf dut').encode());(out/'cand.v').write_bytes(one(wrapper,'module reference_wrapper','module derived_wrapper').encode());
    for n,s in variants.items():
        target=out/(n+'.sv');target.write_bytes(s.encode());vpfile=n+'.vvp';args=[iv,'-B',lib,'-g2012','-s','tb','-DTEST_D=65','-DTEST_R=6','-DTEST_W=4','-o',vpfile,'original.sv',target.name,'ref.v','cand.v','tb.v'];
        with (out/(n+'.compile')).open('xb') as fp:subprocess.run(args,cwd=out,stdout=fp,stderr=subprocess.STDOUT,check=True,timeout=120)
        result=subprocess.run([vp,'-N','-M',lib,vpfile],cwd=out,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120);(out/(n+'.sim')).write_bytes(result.stdout);log=result.stdout.decode();
        if n=='candidate':need(result.returncode==0 and log.splitlines().count('RF_COMPARE_PASS width=65 readers=6 writers=4 edges=4096 lane_checks=61452')==1,'full candidate simulation failed')
        else:need(result.returncode!=0 and re.search(r'^RF_MISMATCH n=\d+ reader=\d+ edges=\d+',log,re.M),'faulty storage accepted by 4-state test')
        mit=miter(stock,s);(out/(n+'.v')).write_bytes(mit.encode());results[n]={}
        for label,opt in ([('initial','-seq 1 -set base_same 1 -set empty 1 -prove same 1 -prove reads_same 1'),('step','-seq 2 -set-at 1 same 1 -set-at 2 stable_q 1 -prove-skip 1 -prove same 1 -prove reads_same 1'),('collision','-seq 2 -set-at 1 active_collision 1 -set-at 1 same 1 -set-at 2 stable_q 1 -set-at 2 same 1 -show active_collision')] if n=='candidate' else [('step','-seq 2 -set-at 1 same 1 -set-at 2 stable_q 1 -prove-skip 1 -prove same 1 -prove reads_same 1')]):
            ys=f'read_verilog -noautowire {n}.v; hierarchy -check -top top; proc; flatten; opt; check -assert; sat {opt} top\n';(out/(n+'-'+label+'.ys')).write_bytes(ys.encode());
            with (out/(n+'-'+label+'.log')).open('xb') as fp:subprocess.run([y,'-Q','-T','-s',n+'-'+label+'.ys'],cwd=out,check=True,stdout=fp,stderr=subprocess.STDOUT,timeout=160)
            lg=(out/(n+'-'+label+'.log')).read_text();tag='SAT solving finished - model found:' if label=='collision' else ('SAT proof finished - no model found: SUCCESS!' if n=='candidate' else 'SAT proof finished - model found: FAIL!');need(lg.count(tag)==1,n+' '+label+' unexpected SAT');results[n][label]='reachable' if label=='collision' else ('equivalent' if n=='candidate' else 'counterexample')
    return dict(scope='FP leaf only, same externally visible write edge and six async read ports. Combinational readback bypass is added; not routed and not integrated into the running design.',base_sha256=h((kit/'CANDIDATE.sha256').read_bytes()),source_sha256={k:h(v.encode()) for k,v in src.items()},derived_leaf_sha256=h(candidate.encode()),target='FP execution unit 1 response -> parent write port 3 -> flat W0',pending_data_bits=65,pending_addr_bits=7,pending_control_bits=2,simulation=dict(edges=4096,read_lane_checks=61452,all_16_enable_masks_each_of_128_addresses=True,three_mutants_rejected=True),proofs=results,tools_sha256={n:h(v.read_bytes()) for n,v in [('yosys',y),('iverilog',iv),('vvp',vp)]})

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','out','yosys','ivroot'):a.add_argument(n,type=Path)
    v=a.parse_args();r=run(v.kit.resolve(strict=True),v.out.resolve(),v.yosys.resolve(strict=True),v.ivroot.resolve(strict=True));(v.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['proofs']))
