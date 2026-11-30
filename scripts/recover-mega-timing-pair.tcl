# Only called by the one-shot, deadline-owned recovery supervisor. No board or bitstream command.
if {$argc!=5 || ![string match {2024.2*} [version -short]]} {error {need Vivado 2024.2 and a supervised ticket}}
lassign $argv mode src sha root ticket
set src [file normalize $src];set root [file normalize $root];set ticket [file normalize $ticket]
if {$mode ni {route_diagnostic capture_only} || [file exists $root] || ![regexp {^[0-9a-f]{64}$} $sha]} {error {invalid recovery request}}
set checker [file join [file dirname [file normalize [info script]]] recover-mega-timing-pair.py]
if {[exec python -I -B $checker --tcl-ticket $ticket $mode $src $sha $root] ne "NATIVE_TICKET_OK $sha"} {error {invalid or expired diagnostic admission}}
puts "FOUR_FILE_DIAGNOSTIC_INPUT=$sha";file mkdir $root;cd $root;set_param general.maxThreads 2
open_checkpoint $src
set cpu [get_clocks -quiet clk_out1_harnessSysPLL]; if {[get_property PART [current_design]] ne {xcvu9p-flga2104-2L-e} || [llength [get_cells -quiet chiptop0]]!=1 || [llength $cpu]!=1 || abs([get_property PERIOD $cpu]-5.714)>0.0001} {error {unexpected live design, part or clock}}
if {$mode eq {route_diagnostic}} {
    # Not post_route.dcp: no post-route optimization, and pre-route work may have
    # been interrupted. The admission receipt names any omitted optional steps.
    route_design -directive Explore
    write_checkpoint [file join $root routed_diagnostic.dcp]
    puts FOUR_FILE_DIAGNOSTIC_ROUTE_SAVED
} else {puts FOUR_FILE_REOPENED_ROUTED_ONLY}
set dir [file join $root reports];file mkdir $dir
# Save primary evidence first, before potentially more expensive diagnostics.
report_route_status -file [file join $dir route.rpt]
report_timing_summary -report_unconstrained -file [file join $dir timing.rpt]
report_timing -to $cpu -delay_type max -max_paths 100 -nworst 1 -input_pins -file [file join $dir cpu-max.rpt]
report_timing -to $cpu -delay_type min -max_paths 12 -nworst 1 -input_pins -file [file join $dir cpu-min.rpt]
check_timing -verbose -file [file join $dir coverage.rpt]
report_cdc -details -file [file join $dir cdc.rpt];report_drc -file [file join $dir drc.rpt]
report_clock_interaction -file [file join $dir interactions.rpt];report_clocks -file [file join $dir clocks.rpt]
report_bus_skew -file [file join $dir bus-skew.rpt];report_pulse_width -file [file join $dir pulse-width.rpt]
report_methodology -file [file join $dir methodology.rpt];report_utilization -hierarchical -file [file join $dir utilization.rpt]
report_exceptions -coverage -file [file join $dir exception-coverage.rpt];report_exceptions -ignored_objects -file [file join $dir ignored-objects.rpt]
report_io -file [file join $dir io.rpt];report_exceptions -ignored -file [file join $dir ignored.rpt]
puts FOUR_FILE_DIAGNOSTICS_COLLECTED_NO_BIT
