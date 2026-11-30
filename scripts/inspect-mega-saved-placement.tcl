# Read only the saved full-chip placement; optional explicit continuation does not run by default.
if {$argc!=3 || ![string match {2024.2*} [version -short]]} {error {usage: capture|resume placed_before_physopt.dcp fresh-output}}
lassign $argv mode dcp root; set dcp [file normalize $dcp]; set root [file normalize $root]
if {$mode ni {capture resume} || [file exists $root] || [file tail $dcp] ne {placed_before_physopt.dcp}} {error {wrong stage or destination}}
set check {import hashlib,sys; h=hashlib.sha256(); f=open(sys.argv[1],'rb'); [h.update(c) for c in iter(lambda:f.read(1<<20),b'')]; print(h.hexdigest())}
set id [exec python -I -B -c $check $dcp]
if {$id ne {3ab4ed3d31716a57b6a2356b2996b745378b81641d989df8145b6d618c62dd49}} {error {not the recovered reference placement}}
file mkdir $root; cd $root;set_param general.maxThreads 2; puts "PLACED_REFERENCE_SHA256=$id"
open_checkpoint $dcp
set clk [get_clocks -quiet clk_out1_harnessSysPLL];if {[llength $clk]!=1 || abs([get_property PERIOD $clk]-5.714)>0.0001 || [get_property PART [current_design]] ne {xcvu9p-flga2104-2L-e}} {error {wrong clock or part}}
proc cpu_rows {out clk} {
    set paths [get_timing_paths -to $clk -delay_type max -max_paths 160 -nworst 1]
    if {[llength $paths]!=160} {error {unexpected CPU capture count}}
    set seen {};set f [open [file join $out cpu-setup.tsv] {WRONLY CREAT EXCL}];puts $f "rank\tslack_ns\tdata_ns\tlevels\tsource\tdestination"
    foreach p $paths {
        set end [get_property ENDPOINT_PIN $p];if {[dict exists $seen $end]} {error {repeated capture endpoint}};dict set seen $end 1
        puts $f [join [list [dict size $seen] [get_property SLACK $p] [get_property DATAPATH_DELAY $p] [get_property LOGIC_LEVELS $p] [get_property STARTPOINT_PIN $p] $end] \t]
    };close $f
    report_timing -to $clk -delay_type max -max_paths 12 -nworst 1 -input_pins -file [file join $out cpu-detail.rpt]
    report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
    report_route_status -file [file join $out route.rpt]
}
if {$mode eq {capture}} {cpu_rows $root $clk; puts PLACED_REFERENCE_CAPTURED_NOT_ROUTED; close_design; exit 0}
# Resume precisely the sealed order after place_design. Never produce a bit here.
phys_opt_design -directive Explore; write_checkpoint [file join $root placed_after_physopt.dcp]
power_opt_design; write_checkpoint [file join $root post_place.dcp]
route_design -directive Explore; write_checkpoint [file join $root routed_before_physopt.dcp]
proc routed_reports {dir clk} {
    file mkdir $dir;cpu_rows $dir $clk
    report_cdc -details -file [file join $dir cdc.rpt];report_drc -file [file join $dir drc.rpt];check_timing -verbose -file [file join $dir coverage.rpt]
    report_pulse_width -file [file join $dir pulse.rpt];report_bus_skew -file [file join $dir skew.rpt];report_clock_interaction -file [file join $dir interactions.rpt];report_methodology -file [file join $dir methodology.rpt]
}
routed_reports [file join $root before-final] $clk
phys_opt_design -directive Explore;write_checkpoint [file join $root post_route.dcp]
routed_reports [file join $root final] $clk; puts REFERENCE_CONTINUATION_NO_BIT
