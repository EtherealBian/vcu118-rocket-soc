# Matched OOC fabric cut. No board sources, hardware interface, bit or timing exceptions.
if {$argc!=6 || ![string match {2024.2*} [version -short]]} {error {usage: inputs fresh-dir case stage source-or-dash source-sha-or-dash}}
lassign $argv input out name mode src source_id
set input [file normalize $input];set out [file normalize $out];set part xcvu9p-flga2104-2L-e
if {$name ni {stock direct_reads} || $mode ni {synth place route} || [file exists $out]} {error {invalid case, stage or existing output}}
file mkdir $out;cd $out;set_param general.maxThreads 1;set_param synth.maxThreads 1
if {$mode eq {synth}} {
    if {$src ne {-} || $source_id ne {-}} {error {unexpected input checkpoint}}
    create_project -in_memory -part $part
    read_verilog -sv [file join $input $name.sv]; read_verilog [file join $input boundary.v]; read_xdc [file join $input clock.xdc]
    synth_design -top busy_boundary -part $part -mode out_of_context -flatten_hierarchy rebuilt
    opt_design
} else {
    set src [file normalize $src];set expected [expr {$mode eq {place}?{optimized.dcp}:{placed.dcp}}]
    if {[file tail $src] ne $expected || [file tail [file dirname $src]] ne $name} {error {wrong source case or step}}
    set check {import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())}
    if {[exec python -I -B -c $check $src] ne $source_id} {error {changed source DCP}}
    puts "BUSY_SOURCE $mode $name $source_id"; open_checkpoint $src
}
set clk [get_clocks -quiet cpu]; if {[llength $clk]!=1 || abs([get_property PERIOD $clk]-5.714)>0.0001 || [get_property PART [current_design]] ne $part} {error {design clock or part mismatch}}
proc inventory {clk} {
    set q {};set r {};set inner {}
    foreach c [all_registers -clock $clk] {
        set n [get_property NAME $c]
        if {[regexp {^(launch|capture)_reg\[([0-9]+)\]$} $n -> bank b]} {
            set key [expr {$bank eq {launch}?{q}:{r}}]; if {[dict exists [set $key] $b]} {error {duplicate boundary FF}};dict set $key $b $c
        } else {lappend inner $c}
    }
    if {[dict size $q]!=169 || [dict size $r]!=8 || [llength $inner]<100} {error {incorrect registered boundary or missing state}}
    for {set i 0} {$i<169} {incr i} {dict get $q $i};for {set i 0} {$i<8} {incr i} {dict get $r $i};return [list $q $r $inner]
}
proc sample {f group bit from to kind detail} {
    set p [get_timing_paths -quiet -from $from -to $to -delay_type $kind -max_paths 1 -nworst 1]; if {[llength $p]!=1} {error "missing $group $bit $kind path"}
    puts $f [join [list $group $bit $kind [get_property STARTPOINT_PIN $p] [get_property ENDPOINT_PIN $p] [get_property SLACK $p] [get_property DATAPATH_DELAY $p] [get_property LOGIC_LEVELS $p]] \t]
    if {$detail} {report_timing -of_objects $p -input_pins -file [format {detail-%s-%s-%s.rpt} $group $bit $kind]}
}
proc measure {input clk} {
    lassign [inventory $clk] q r inner;set all [all_registers -clock $clk];set dp [get_pins -of_objects $inner -filter {DIRECTION == IN && IS_CLOCK == 0}];if {![llength $dp]} {error {no interior capture pins}}
    set f [open paths.tsv {WRONLY CREAT EXCL}];puts $f "group\tbit\tkind\tfrom\tto\tslack_ns\tdata_ns\tlevels"
    set fast {};set fd [open [file join $input fast-bits.txt] r];set raw [split [string trim [read $fd]] \n];close $fd
    if {[llength $raw]!=32} {error {wrong fast launch count}}
    foreach line $raw {lassign $line label b;if {[dict exists $fast $b]} {error {repeated fast input}};dict set fast $b 1;sample $f fast $b [dict get $q $b] $dp max 0}
    set ff {};foreach b [dict keys $fast] {lappend ff [dict get $q $b]}
    sample $f fast_worst all $ff $dp max 1
    foreach kind {max min} {
        sample $f feedback all $inner $dp $kind 1
        for {set b 0} {$b<8} {incr b} {set d [get_pins [dict get $r $b]/D];sample $f read $b $inner $d $kind 1;sample $f anyread $b $all $d $kind 0}
    };close $f
    report_timing_summary -report_unconstrained -file timing.rpt;report_utilization -file utilization.rpt
}
inventory $clk
if {$mode eq {synth}} {write_checkpoint optimized.dcp; measure $input $clk}
if {$mode eq {place}} {place_design; inventory $clk; write_checkpoint placed.dcp}
if {$mode eq {route}} {route_design; write_checkpoint routed.dcp;measure $input $clk;report_route_status -file route.rpt}
puts "BUSY_FINISHED $mode $name"
