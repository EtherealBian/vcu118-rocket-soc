# Resume the interrupted recovery whole-SoC physical implementation. The two
# implementation stage files are from the sealed kit. Only add checkpoints and
# reports; do not emit a bitstream or contact hardware on this diagnostic run.
if {$argc != 3} {error {usage: sealed-kit original-post_opt.dcp fresh-output}}
lassign $argv kit src out
set kit [file normalize $kit]; set src [file normalize $src]; set out [file normalize $out]
if {[file exists $out] || ![string match {2024.2*} [version -short]]} {error {need fresh output and Vivado 2024.2}}
set scriptdir [file join $kit shell xilinx common tcl]
proc verify_bytes {path expected} {
    set check {import hashlib,sys; f=open(sys.argv[1],'rb'); h=hashlib.sha256(); [h.update(c) for c in iter(lambda:f.read(4*1024*1024), b'')]; print(h.hexdigest())}
    if {[exec python -I -B -c $check $path] ne $expected} {error "wrong input: [file tail $path]"}
}
verify_bytes $src 5df3cc63d45b8ac00810195f62badf0ab6571d653aa6a88b9e21a5a4f46914c1
verify_bytes [file join $kit CANDIDATE.sha256] ce0ef1171c7b0077282602c5c97230d03850b71c350c6c9ddcdf0b7ebcb5a456
foreach {name id} {place.tcl 7e1d17a1b95662a7518d1cec90a75c9d625ffa527c41b517b357a9224a29cdac route.tcl 25ae17054a5973ac10ef4dccf9f063e560f85f00ffd290cc75ff005cae6e6a5d vcu-endpoints.tcl 1c0b864e6faefc190c3a73720c890623649de60323cc260e15c40ce70b7df69a} {verify_bytes [file join $scriptdir $name] $id}
set wrkdir [file join $out obj]; file mkdir $wrkdir; cd $out
set_param general.maxThreads 2
puts RESUME_VERIFIED_RECOVERY_OPT_DCP
open_checkpoint $src
set cpu [get_clocks -quiet clk_out1_harnessSysPLL]
if {[llength $cpu]!=1 || abs([get_property PERIOD $cpu]-5.714)>0.0001 || [get_property PART [current_design]] ne {xcvu9p-flga2104-2L-e}} {error {wrong design clock or part}}
proc collect_physical {dir} {
    if {[file exists $dir]} {error {non-fresh diagnostics}}; file mkdir $dir
    report_route_status -file [file join $dir route.rpt]
    report_timing_summary -report_unconstrained -file [file join $dir timing.rpt]
    report_timing -to [get_clocks clk_out1_harnessSysPLL] -delay_type max -max_paths 40 -nworst 1 -input_pins -file [file join $dir cpu-max.rpt]
    check_timing -verbose -file [file join $dir coverage.rpt]
    report_cdc -details -file [file join $dir cdc.rpt]; report_drc -file [file join $dir drc.rpt]
    report_clocks -file [file join $dir clocks.rpt]; report_clock_interaction -file [file join $dir interactions.rpt]
    report_bus_skew -file [file join $dir bus-skew.rpt]; report_pulse_width -file [file join $dir pulse-width.rpt]
    report_methodology -file [file join $dir methodology.rpt]
}
proc save_boundary {cmd op} {
    if {$op ne {enter}} {error {unexpected boundary type}}
    if {[lindex $cmd 0] eq {power_opt_design}} {
        if {$cmd ne {power_opt_design} || $::stage ne {place}} {error {unexpected power optimization}}
        set name placed_after_physopt.dcp
    } elseif {[lrange $cmd 1 end] ne {-directive Explore}} {error {unexpected physopt directive}
    } elseif {$::stage eq {route}} {
        if {![file isfile [file join $::wrkdir routed_before_physopt.dcp]]} {error {routed checkpoint missing}}
        collect_physical [file join $::wrkdir review-before-route-physopt]; puts RESUME_PRE_FINAL_REPORTS_SAVED; return
    } else {set name placed_before_physopt.dcp}
    write_checkpoint [file join $::wrkdir $name]; puts "RESUME_SAVED $name"
}
trace add execution phys_opt_design enter save_boundary
trace add execution power_opt_design enter save_boundary
foreach stage {place route} {puts "RESUME_STAGE=$stage"; source [file join $scriptdir $stage.tcl]}
collect_physical [file join $wrkdir review-final]
puts RESUME_FINAL_REPORTS_SAVED_NO_BIT
