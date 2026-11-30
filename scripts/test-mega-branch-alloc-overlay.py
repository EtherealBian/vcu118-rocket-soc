#!/usr/bin/env python3
"""Try a registered dispatch-event representation for BOOM's 20 branch allocation rows."""
import argparse
import csv,sys
from functools import lru_cache
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess

HERE=Path(__file__).resolve().parent
LANES=range(4);ROWS=range(20);MODULES=('RenameFreeList','RenameFreeList_1')
BASE='90adcc9d3f92cc9528d2a27edb019344f1fc7f222700907df6c0a03008ad3faf'

def need(x,msg):
    if not x:raise ValueError(msg)
def h(s):return sha256(s).hexdigest()
def one(s,a,b):
    need(s.count(a)==1,'missing/ambiguous '+a[:60]);return s.replace(a,b)
def only(p,s):
    xs=re.findall(p,s,re.M);need(len(xs)==1,'missing/ambiguous '+p[:80]);return xs[0]
def sel(i):return 'r_sel'+('_'+str(i) if i else '')
def hits(tag):return '{'+', '.join(f'(vcu_valid_{i} & (vcu_tag_{i} == {tag}))' for i in reversed(LANES))+'}'
def update(saved,flags):
    def allow(i):return f'~(|{flags})' if not i else f'(~(|{flags}) | (|{flags}[{i-1}:0]))'
    return ' | '.join([saved+' & {128{~(|'+flags+')}}']+[f'vcu_add_{i} & {{128{{{allow(i)}}}}}' for i in LANES])

def derive(src,indexed):
    # Preserve every control/public output and free_list update. Only rewrite
    # the representation of the branch-history rows, with no cycle of delay.
    anchor='  wire [31:0][127:0] _GEN_127 = '; need(src.count(anchor)==1,'unexpected recovery selector')
    hdr=[]; seq=[]; init=[]
    for i in LANES:
        for stem,width,n in [('preg','[6:0] ',sel(i)),('req','',f'io_reqs_{i}'),('tag','[4:0] ',f'io_ren_br_tags_{i}_bits'),('valid','',f'io_ren_br_tags_{i}_valid')]:
            q=f'vcu_{stem}_{i}';hdr.append(f'  reg {width}{q};');seq.append(f'    {q} <= {n};')
            if stem in ('valid','req'):init.append(f"        {q} = 1'b0;")
        hdr.append(f"  wire [127:0] vcu_add_{i} = (128'h1 << vcu_preg_{i}) & {{128{{vcu_req_{i}}}}};")
    alias=['br_alloc_lists_'+str(i if i<20 else 0) for i in reversed(range(32))]
    lookup='{' + ', '.join('{'+n+'}' for n in alias)+'}';need((anchor+lookup+';') in src,'unexpected out-of-range mapping')
    for b in ROWS:
        n=f'br_alloc_lists_{b}';base=f'vcu_base_{b}';flags=f'vcu_hits_{b}'
        decl=only(r'^  reg\s+\[127:0\]\s+'+n+';',src)
        src=one(src,decl,f'  reg [127:0] {base};\n  wire [127:0] {n};');hdr.extend([f"  wire [3:0] {flags} = "+hits(f"5'h{b:x}")+';',f'  assign {n} = '+update(base,flags)+';'])
        assignment=only(r'^    '+n+r' <= [^;]+;',src);need(' ? ' in assignment and assignment.endswith(f': {n} & ~br_deallocs | alloc_masks_0;'),'changed original update')
        src=one(src,assignment,f'    {base} <= {n} & ~br_deallocs;');src=one(src,'        '+n+' = {','        '+base+' = {')
    src=one(src,'    vcu_base_0 <=','\n'.join(seq)+'\n    vcu_base_0 <=');src=one(src,'        vcu_base_0 = {','\n'.join(init)+'\n        vcu_base_0 = {');src=one(src,anchor,'\n'.join(hdr)+'\n'+anchor)
    if indexed:
        src=one(src,anchor+lookup+';',anchor+lookup.replace('br_alloc_lists_','vcu_base_')+';')
        old='  wire [127:0]       br_deallocs = _GEN_127[io_brupdate_b2_uop_br_tag] & {128{io_brupdate_b2_mispredict}};'
        new="  wire [4:0] vcu_recovery_tag = io_brupdate_b2_uop_br_tag < 5'd20 ? io_brupdate_b2_uop_br_tag : 5'd0;\n  wire [3:0] vcu_recovery_hits = "+hits('vcu_recovery_tag')+';\n  wire [127:0] br_deallocs = ('+update('_GEN_127[io_brupdate_b2_uop_br_tag]','vcu_recovery_hits')+') & {128{io_brupdate_b2_mispredict}};';src=one(src,old,new)
    return src

def factored(src):
    # No state encoding change: distribute suffix masks by allocating lane,
    # sharing four one-bit grants per branch row rather than selecting wide masks.
    hdr=[]
    for b in ROWS:
        n=f'br_alloc_lists_{b}';flags=f'vcu_now_{b}';terms=[f'({n} & ~br_deallocs & {{128{{~(|{flags})}}}})'];tag=f"5'h{b:x}"
        hdr.append(f'  wire [3:0] {flags} = {{'+', '.join(f'(io_ren_br_tags_{i}_valid & (io_ren_br_tags_{i}_bits == {tag}))' for i in reversed(LANES))+'};')
        for i in LANES:
            # If multiple lanes create the same branch tag, the union of all
            # suffixes equals the suffix of the oldest matching lane.
            allow=f'~(|{flags})' if i==0 else f'((|{flags}[{i-1}:0]) | ~(|{flags}[3:{i}]))'
            g=f'vcu_grant_{b}_{i}';hdr.append(f'  wire {g} = io_reqs_{i} & {allow};');terms.append(f'(allocs_{i} & {{128{{{g}}}}})')
        old=only(r'^    '+n+r' <= [^;]+;',src);src=one(src,old,'    '+n+' <= '+' | '.join(terms)+';')
    anchor='  wire [31:0][127:0] _GEN_127 = ';return one(src,anchor,'\n'.join(hdr)+'\n'+anchor)

def predecode(src):
    # Store the tag comparisons, but not the late branch-valid or request gates.
    # The latter two dispatch inputs still terminate directly on FFs.
    for i in LANES:
        d=f'  reg [4:0] vcu_tag_{i};';u=f'    vcu_tag_{i} <= io_ren_br_tags_{i}_bits;'
        src=one(src,d,'\n'.join(f'  reg vcu_match_{i}_{b};' for b in ROWS));src=one(src,u,'\n'.join(f"    vcu_match_{i}_{b} <= io_ren_br_tags_{i}_bits == 5'h{b:x};" for b in ROWS))
        for b in ROWS:src=one(src,f"(vcu_tag_{i} == 5'h{b:x})",f'vcu_match_{i}_{b}')
    return src

def check_parent(src,core,name,case):
    block=re.search(r'^  '+name+r' freelist \((.*?)^  \);',src,re.M|re.S)[1]
    prefix='RenameStage'+('_1' if case else '');inst='fp_rename_stage' if case else 'rename_stage';top=re.search(r'^  '+prefix+' '+inst+r' \((.*?)^  \);',core,re.M|re.S)[1]
    for i in LANES:
        for port,net in [(f'io_reqs_{i}',f'freelist_io_reqs_{i}'),(f'io_ren_br_tags_{i}_valid',f'ren2_br_tags_{i}_valid')]:
            need(only(r'^\s*\.'+port+r'\s*\((\w+)\)',block)==net and f'io_dis_fire_{i}' in only(r'^  wire\s+'+net+r' = ([^;]+);',src),'wrong dispatch connection')
        field='r_uop'+('_'+str(i) if i else '')+'_';q=f'_io_ren_stalls_{i}_T';req=only(r'^  wire\s+freelist_io_reqs_'+str(i)+r' = ([^;]+);',src);branch=only(r'^  wire\s+ren2_br_tags_'+str(i)+r'_valid = ([^;]+);',src)
        need(req==field+'ldst_val & '+q+f' & io_dis_fire_{i}' and branch==f'io_dis_fire_{i} & ('+field+'is_br & ~'+field+'is_sfb | '+field+'is_jalr)','late dispatch cones changed')
        need(only(r'^  wire\s+'+q+r' = ([^;]+);',src)==field+f"dst_rtype == 2'h{case}",'different register-file test')
        for leaf in ('dst_rtype','ldst_val','is_br','is_sfb','is_jalr','br_tag'):
            only(r'^  reg\s+(?:\[\d+:0\]\s+)?'+field+leaf+r';',src)
        need(only(r'^\s*\.io_ren_br_tags_'+str(i)+r'_bits\s*\((\w+)\)',block)==field+'br_tag','branch tag not from held rename uop')
        need(only(r'^\s*\.io_dis_fire_'+str(i)+r'\s*\((\w+)\)',top)==f'dis_fire_{i}','wrong core dispatch source')

    for ctrl in ('uop_br_tag','mispredict'):
        port='io_brupdate_b2_'+ctrl
        need(only(r'^\s*\.'+port+r'\s*\((\w+)\)',block)==port and only(r'^\s*\.'+port+r'\s*\((\w+)\)',top)=='b2_'+ctrl,'different correction input')
        only(r'^  reg\s+(?:\[\d+:0\]\s+)?b2_'+ctrl+r';',core)

def lower(src,module,overlay,measurement=False,unused=()):
    # Exact one-column projection from the actual declarations/assignments, not a
    # second handwritten model. Every supported vector expression is bitwise, a
    # 32-row mux, or a one-hot allocation. The address lemma covers that decoder.
    clean='\n'.join(s.partition('//')[0].rstrip() for s in src.splitlines());defs={};assign={};seq={}
    for ln in clean.splitlines():
        m=re.fullmatch(r'  (wire|reg)\s+(?:(\[[\d:]+\](?:\[[\d:]+\])?)\s+)?(\w+)(?: = ([^;]+))?;',ln)
        if m:need(m[3] not in defs,'duplicate declaration');defs[m[3]]=(m[1],m[2] or '',m[4]);continue
        m=re.fullmatch(r'  assign (\w+) = (.+);',ln)
        if m:assign[m[1]]=m[2];continue
        m=re.fullmatch(r'    (\w+) <= (.+);',ln)
        if m:seq[m[1]]=m[2]
    inputs={'clock':'','io_brupdate_b2_uop_br_tag':'[4:0]','io_brupdate_b2_mispredict':''}
    for i in LANES:inputs.update({f'io_reqs_{i}':'',f'io_ren_br_tags_{i}_valid':'',f'io_ren_br_tags_{i}_bits':'[4:0]',f'match_{i}':''})
    decls=[];eq=[];seen=set(); used=set()
    def visit(n):
        if n in inputs:used.add(n);return
        if n in seen:return
        seen.add(n);t,w,x=defs[n]; y=seq[n] if t=='reg' else (x if x is not None else assign[n])
        decoder=re.fullmatch(r'allocs_([0-3])',n); captured=re.fullmatch(r'vcu_preg_([0-3])',n); calc=re.fullmatch(r'vcu_add_([0-3])',n)
        if decoder:
            i=int(decoder[1]);need(w=='[127:0]' and y=="128'h1 << "+sel(i),'unknown allocation decoder');y=f'match_{i}';w=''
        elif captured:
            i=int(captured[1]);need(w=='[6:0]' and y==sel(i),'unrelated sampled allocation address');y=f'match_{i}';w=''
        elif calc:
            i=int(calc[1]);need(w=='[127:0]' and y==f"(128'h1 << vcu_preg_{i}) & {{128{{vcu_req_{i}}}}}",'unknown captured decoder');w='';y=f'vcu_preg_{i} & vcu_req_{i}'
        else:
            if w=='[31:0][127:0]':need(n=='_GEN_127','unexpected matrix');w='[31:0]'
            elif w=='[127:0]':w=''
            need(w in ('','[31:0]','[3:0]','[4:0]'),'unexpected cross-column width '+w)
            y=y.replace("128'h0","1'b0").replace('{128{','{1{');need('<<' not in y and '>>' not in y,'non-bitwise operand')
        decls.append(f'{t} {w} {n};');eq.append(f'always @(posedge clock) {n} <= {y};' if t=='reg' else f'assign {n} = {y};')
        for dep in re.findall(r'\b[A-Za-z_]\w*',re.sub(r"\d+'[hdb][a-fA-F0-9_]+",'0',y)):visit(dep)
    for b in ROWS:visit(f'br_alloc_lists_{b}')
    visit('br_deallocs');need(used|{'clock'}==set(inputs)-set(unused),'cut interface not fully connected: '+str(sorted(set(inputs)-used-{'clock'})));rows='{'+','.join('br_alloc_lists_'+str(b) for b in reversed(ROWS))+'}'
    state=rows.replace('br_alloc_lists_','vcu_base_') if overlay else rows
    outs=['output [19:0] rows','output recover']+([] if measurement else ['output [19:0] bases','output quiet']);ports=[f'input {w} {n}' for n,w in inputs.items()]+outs
    vals=[f'assign rows = {rows};','assign recover = br_deallocs;']
    if not measurement:vals+=['assign bases = '+state+';', 'assign quiet = '+('~('+' | '.join(f'vcu_{k}_{i}' for k in ('req','valid') for i in LANES)+')' if overlay else "1'b1")+';']
    return '\n'.join([f'module {module}('+', '.join(ports)+');',*decls,*eq,*vals,'endmodule','']),inputs

def miter(inputs):
    ports=', '.join(f'input {w} {n}' for n,w in inputs.items());args=', '.join(f'.{n}({n})' for n in inputs);outs=['equal_rows','equal_recover','initial_encoding','both_recover']
    return '\n'.join(['module compare('+ports+', '+', '.join('output '+n for n in outs)+');','wire [19:0] a,b,ab,bb; wire ar,br,aq,bq;', 'gold g('+args+',.rows(a),.recover(ar),.bases(ab),.quiet(aq));','cand c('+args+',.rows(b),.recover(br),.bases(bb),.quiet(bq));','assign equal_rows=(a==b);assign equal_recover=(ar==br);assign initial_encoding=(a==bb) & bq;assign both_recover=ar & br;endmodule',''])

def mapping(mod):
    cells=Counter();ff=set();pins=mod['ports'];inputs={b for p in pins.values() if p['direction']=='input' for b in p['bits']};ends=[];drivers={}
    for c in mod['cells'].values():
        t=c['type'];cells[t]+=1;ports=c['connections'];
        if t.startswith('FD'):
            ff.update(ports['Q']);ends += [b for n,bits in ports.items() if n not in ('C','Q') for b in bits if isinstance(b,int)];continue
        need(re.fullmatch(r'LUT[1-6]|MUXF[789]|INV|MUXCY|XORCY',t),'unexpected '+t);o=[b for n,z in ports.items() if c['port_directions'][n]=='output' for b in z];need(len(o)==1 and o[0] not in drivers,'bad driver');drivers[o[0]]=[b for n,z in ports.items() if c['port_directions'][n]=='input' for b in z]
    groups={'requests':{pins[f'io_reqs_{i}']['bits'][0] for i in LANES},'branch_valids':{pins[f'io_ren_br_tags_{i}_valid']['bits'][0] for i in LANES},'register_q':ff,'recovery_tag':set(pins['io_brupdate_b2_uop_br_tag']['bits'])};levels={}
    for label,roots in groups.items():
        @lru_cache(None)
        def depth(b):
            if b in roots:return 0
            if b in ff or b in inputs or b in ('1','0'):return -10000
            need(b in drivers,'unknown driver');return 1+max(map(depth,drivers[b]))
        ds=[max(map(depth,z)) for z in (ends,pins['recover']['bits'],pins['rows']['bits'])];levels[label]=[x if x>=0 else None for x in ds]
    return dict(primitive_counts=dict(sorted(cells.items())),depth_to_ff_recovery_and_row=levels)

def run(kit,out,y):
    lock=(kit/'CANDIDATE.sha256').read_bytes();need(h(lock)==BASE and kit!=out and kit not in out.parents and out not in kit.parents and not out.exists(),'incorrect kit/output');out.mkdir(mode=0o700)
    leaves={};srcs={};rawproof=json.loads((HERE.parent/'docs/perf-mega175-deferred-busy.json').read_bytes());abc=Path(shutil.which('berkeley-abc')).resolve(strict=True);need(h(y.read_bytes())==rawproof['yosys_sha256'] and h(abc.read_bytes())==rawproof['abc_sha256'],'different mapper')
    for n in (*MODULES,'RenameStage','RenameStage_1','BoomCore'):
        p='rtl/'+n+'.sv';data=(kit/p).read_bytes();leaves[n]=h(data);need((leaves[n]+'  '+p).encode() in lock.splitlines(),'changed input');srcs[n]=data.decode()
    cuts={};hashes={};maps={};proof={}
    def write(n,s):(out/n).write_bytes(s.encode())
    for j,name in enumerate(MODULES):
        raw=srcs[name];check_parent(srcs['RenameStage'+('_1' if j else '')],srcs['BoomCore'],name,j)
        for label,src in [('stock',raw),('factored',factored(raw)),('overlay',derive(raw,False)),('indexed',derive(raw,True)),('predecoded',predecode(derive(raw,False)))]:
            write(label+'-'+name+'.sv',src);hashes.setdefault(label,{})[name]=h(src.encode());cut,inp=lower(src,'unit',label not in ('stock','factored')); mcut,_=lower(src,'unit',label not in ('stock','factored'),True)
            if j==0: cuts[label]=(cut,mcut,src)
            else:need(cuts[label][0]==cut and cuts[label][1]==mcut,'integer and FP logic differ')
    def tool(n,cmd):
        write(n+'.ys',cmd+'\n');log=out/(n+'.log')
        with log.open('xb') as f:subprocess.run([y,'-Q','-T','-s',n+'.ys'],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=220)
        return log.read_text()
    def result(name,log,ok):
        need((log.count('SAT proof finished - no model found: SUCCESS!'),log.count('SAT proof finished - model found: FAIL!'))==((1,0) if ok else (0,1)),'unexpected SAT result '+name);return 'proved' if ok else 'counterexample'
    write('decoder.v',"module proof(input clk,input [6:0] p,col,output ok);wire [127:0] decode=128'h1<<p;reg m;reg[6:0] rp,rc;always @(posedge clk) begin m<=decode[col];rp<=p;rc<=col;end wire[127:0] d=128'h1<<rp;assign ok=m==d[rc];endmodule\n")
    proof['decoder_after_edge']=result('decoder',tool('decoder','read_verilog decoder.v; hierarchy -top proof; proc; opt; check -assert; sat -seq 2 -prove-skip 1 -prove ok 1 proof'),True)
    write('gold.v',one(cuts['stock'][0],'module unit(','module gold('));write('miter.v',miter(inp)); idx=cuts['indexed'][2]
    bad1=one(idx,'vcu_base_9 <= br_alloc_lists_9 & ~br_deallocs;','vcu_base_9 <= br_alloc_lists_9;');bad2=one(idx,"? io_brupdate_b2_uop_br_tag : 5'd0;","? io_brupdate_b2_uop_br_tag : 5'd1;");bad3=one(idx,'vcu_tag_3 <= io_ren_br_tags_3_bits;','vcu_tag_3 <= io_ren_br_tags_2_bits;');
    term='vcu_add_2 & {128{(~(|vcu_hits_7) | (|vcu_hits_7[1:0]))}}';bad4=one(idx,term,term.replace('[1:0]','[2:0]'))
    modes=[(n,c,('initial','read','step','collision')) for n,(c,_,_) in cuts.items() if n!='stock']+[(n,lower(s,'unit',True,unused=('io_ren_br_tags_3_bits',) if n=='wrong_lane3' else ())[0],(m,)) for n,s,m in [('skip_kill',bad1,'step'),('bad_alias',bad2,'read'),('wrong_lane3',bad3,'step'),('include_own_lane',bad4,'step')]]
    for label,cut,checks in modes:
        write(label+'.v',one(cut,'module unit(','module cand('));proof[label]={};common=f'read_verilog -noautowire gold.v {label}.v miter.v; hierarchy -check -top compare; proc; flatten; opt; check -assert; sat '
        for n in checks:
            args={'initial':'-seq 1 -set-at 1 initial_encoding 1 -prove equal_rows 1 -prove equal_recover 1','read':'-seq 1 -set-at 1 equal_rows 1 -prove equal_recover 1','step':'-seq 2 -set-at 1 equal_rows 1 -prove-skip 1 -prove equal_rows 1 -prove equal_recover 1','collision':'-seq 2 -set-at 1 equal_rows 1 -set-at 1 io_ren_br_tags_0_valid 1 -set-at 1 io_ren_br_tags_0_bits 0 -set-at 1 io_ren_br_tags_3_valid 1 -set-at 1 io_ren_br_tags_3_bits 0 -set-at 1 io_reqs_2 1 -set-at 1 match_2 1 -set-at 2 io_brupdate_b2_uop_br_tag 31 -set-at 2 io_brupdate_b2_mispredict 1 -set-at 2 both_recover 1 -show both_recover'}[n];lg=tool(label+'-'+n,common+args+' compare')
            if n=='collision':need(lg.count('SAT solving finished - model found:')==1,'unreachable collision witness');proof[label][n]='reachable'
            else:proof[label][n]=result(n,lg,label in ('indexed','overlay','predecoded','factored'))
    for n,(cut,mc,_) in cuts.items():
        write(n+'-map.v',mc);lg=tool(n+'-map',f'read_verilog -noautowire {n}-map.v; synth_xilinx -family xcup -top unit -flatten; check -assert; write_json {n}-map.json');need('Running ABC command' in lg,'missing mapper');maps[n]=mapping(json.loads((out/(n+'-map.json')).read_bytes())['modules']['unit'])
    return dict(scope='Physical-register-column projected branch-history state, all 20 branch tags and four lanes; full 128-bit registered decoder lemma. Arbitrary related initial state; the original branch rows are not reset. xcup isolated structural depths, not time, register allocation throughput or FPGA timing.',physical_base_sha256=BASE,original_sources=leaves,production_derived_sha256=hashes,one_column_cuts_sha256={n:h(v[0].encode()) for n,v in cuts.items()},proofs=proof,mapping=maps,yosys_sha256=h(y.read_bytes()),abc_sha256=h(abc.read_bytes()))

def locate(tsv):
    ref=json.loads((HERE.parent/'docs/perf-mega175-saved-placement.json').read_bytes());need(h(tsv.read_bytes())==ref['report_sha256']['cpu-setup.tsv'],'not the verified reference placement table');rows=list(csv.DictReader(tsv.read_text().splitlines(),delimiter='\t'));prefix='chiptop0/system/tile_prci_domain/element_reset_domain_boom_tile/';need(len(rows)==ref['sampled_endpoints']==160,'not the full sample');out={}
    for domain in ('rename_stage','fp_rename_stage'):
        stem='core/'+domain+'/freelist';m=[r for r in rows if r['destination'].startswith(prefix+stem+'/')];need(len(m)==ref['by_destination_subtree'][stem],'missing free-list destinations');groups=Counter()
        for r in m:
            a=re.fullmatch(r'br_alloc_lists_(\d+)_reg\[(\d+)\]/D',r['destination'][len(prefix+stem+'/'):]);need(a and int(a[1]) in ROWS and int(a[2]) in range(128),'not a branch allocation row');groups[int(a[1])]+=1
        starts=Counter(r['source'][len(prefix):] for r in m);need(set(starts)=={'dcache/mshrs/mshrs_5/state_reg[2]/C'},'different source family');out[domain]=dict(destination_count=len(m),first_rank=int(m[0]['rank']),worst_estimate_ns=m[0]['slack_ns'],last_estimate_ns=m[-1]['slack_ns'],grouped_by_branch_row={str(k):v for k,v in sorted(groups.items())},source_families=dict(starts),logic_levels=sorted({int(r['levels']) for r in m}))
    return dict(scope='Only the 160 worst CPU setup endpoints of the recovered reference placement. Not a path report for the running four-file candidate; the TSV does not identify every intermediate gate.',reference_placement_sha256=ref['checkpoint_sha256'],table_sha256=h(tsv.read_bytes()),regions=out)

if __name__=='__main__':
    if sys.argv[1:2]==['--locate'] and len(sys.argv)==3:print(json.dumps(locate(Path(sys.argv[2])),indent=2));sys.exit(0)
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('kit','out','yosys'):p.add_argument(n,type=Path)
    a=p.parse_args();r=run(a.kit.resolve(strict=True),a.out.resolve(),a.yosys.resolve(strict=True));(a.out/'result.json').write_bytes((json.dumps(r,indent=2)+'\n').encode());print(json.dumps(r['proofs']))
