# Two separate Vivado processes on the exact four-wide placed design. Offline only.
if {$argc != 4 || [version -short] ne {2024.2}} {error {expected Vivado 2024.2 and capture|route input.dcp fresh-directory python-executable}}
lassign $argv mode src out py
set src [file normalize $src];set out [file normalize $out]
if {$mode ni {capture route} || [file exists $out]} {error {invalid mode or stale directory}}
set digest [exec $py -I -B -c {import hashlib,sys; f=open(sys.argv[1],'rb'); print(hashlib.file_digest(f,'sha256').hexdigest())} $src]
if {$digest ne {1b14768b5c293550bb80a18e9bf74f78bb1cffe6d15228edb6d40ec9dde69031}} {error {wrong placed design}}
file mkdir $out; cd $out; set_param general.maxThreads 2
puts "PAIR_RESTART_INPUT $mode $digest"
open_checkpoint $src
set cpu [get_clocks -quiet clk_out1_harnessSysPLL]
if {[get_property PART [current_design]] ne {xcvu9p-flga2104-2L-e} || [llength [get_cells -quiet chiptop0]] != 1 || [llength $cpu]!=1 || abs([get_property PERIOD $cpu]-5.714) > 0.0001} {error {wrong board design or CPU constraint}}
if {$mode eq {route}} {
    route_design -directive Explore
    write_checkpoint [file join $out routed_diagnostic.dcp]
    puts PAIR_RESTART_ROUTED_CHECKPOINT_SAVED
}
set paths [get_timing_paths -to $cpu -delay_type max -max_paths 160 -nworst 1]; set seen [dict create]
if {[llength $paths]!=160} {error {short setup endpoint sample}}
set f [open [file join $out cpu-setup.tsv] {WRONLY CREAT EXCL}]; puts $f "rank\tslack_ns\tdata_ns\tlevels\tsource\tdestination"
foreach p $paths {
    set dst [get_property ENDPOINT_PIN $p]; if {[dict exists $seen $dst]} {error {duplicate endpoint}};dict set seen $dst 1
    puts $f [join [list [dict size $seen] [get_property SLACK $p] [get_property DATAPATH_DELAY $p] [get_property LOGIC_LEVELS $p] [get_property STARTPOINT_PIN $p] $dst] \t]
}; close $f
report_timing -to $cpu -delay_type max -max_paths 12 -nworst 1 -input_pins -file [file join $out cpu-detail.rpt]
report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
report_route_status -file [file join $out route.rpt]
if {$mode eq {route}} {
    report_timing -to $cpu -delay_type min -max_paths 12 -nworst 1 -input_pins -file [file join $out cpu-min.rpt]
    check_timing -verbose -file [file join $out coverage.rpt]
    report_cdc -details -file [file join $out cdc.rpt];report_drc -file [file join $out drc.rpt]
    report_clock_interaction -file [file join $out interactions.rpt];report_clocks -file [file join $out clocks.rpt]
    report_bus_skew -file [file join $out bus-skew.rpt];report_pulse_width -file [file join $out pulse-width.rpt]
    report_methodology -file [file join $out methodology.rpt];report_utilization -hierarchical -file [file join $out utilization.rpt]
    report_exceptions -coverage -file [file join $out exception-coverage.rpt]; report_exceptions -ignored -file [file join $out ignored.rpt]
    report_io -file [file join $out io.rpt]
}; puts "PAIR_RESTART_REPORTS_WRITTEN $mode"; close_design
