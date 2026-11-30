# Full-chip timing candidate. init prepares the real board/IP project without
# occupying a Vivado instance while a reference is placing or routing. Full implementation
# always creates a fresh project and stays in the same process through routing.
if {$argc ni {3 4} || ![string match {2024.2*} [version -short]]} {error {need Vivado 2024.2: init|check|verify-fresh|full sealed-kit run ?qualified-init?}}
lassign $argv mode kit run initref
set kit [file normalize $kit]; set run [file normalize $run]
set scripts_dir [file dirname [file normalize [info script]]]
set pair_seal [exec python -I -B [file join $scripts_dir review-mega-timing-project.py] --kit-only $kit]
if {$pair_seal ne {90adcc9d3f92cc9528d2a27edb019344f1fc7f222700907df6c0a03008ad3faf}} {error {candidate seal mismatch}}
set scriptdir [file join $kit shell xilinx common tcl]
set top VCU118FPGATestHarness; set wrkdir [file join $run obj]; set ipdir [file join $wrkdir ip]
set_param general.maxThreads 2; set_param synth.maxThreads 2; set_param messaging.defaultLimit 1000000
proc design_inputs {} {
    set out {}
    foreach name {sources_1 constrs_1} {
        set fs [get_filesets $name]
        lappend out $name [get_property NAME [get_files -of_objects $fs]]
        if {$name eq {sources_1}} {lappend out [get_property INCLUDE_DIRS $fs] [get_property VERILOG_DEFINE $fs]}
    }
    lappend out [get_property PART [current_project]] [lsort [get_property NAME [get_ips]]] [get_property NAME [get_files -compile_order sources -used_in synthesis]]
    return $out
}
proc ready {command op} {
    if {$op ne {enter} || $command ne {synth_design -top VCU118FPGATestHarness -flatten_hierarchy rebuilt}} {error {unexpected synthesis invocation}}
    set f [open [file join $::run project-state.tcldata] {WRONLY CREAT EXCL}]; puts -nonewline $f [design_inputs]; close $f
    close_project; puts PAIR_PROJECT_SAVED_BEFORE_SYNTH; exit 0
}
proc reports {dir} {
    if {[file exists $dir]} {error {stale routed evidence}}; file mkdir $dir
    report_route_status -file [file join $dir route.rpt]; report_timing_summary -report_unconstrained -file [file join $dir timing.rpt]
    set cpu [get_clocks -quiet clk_out1_harnessSysPLL]; if {[llength $cpu]!=1 || abs([get_property PERIOD $cpu]-5.714)>0.0001} {error {wrong clock}}
    report_timing -to $cpu -delay_type max -max_paths 100 -nworst 1 -input_pins -file [file join $dir cpu-max.rpt]
    check_timing -verbose -file [file join $dir coverage.rpt]; report_cdc -details -file [file join $dir cdc.rpt]
    report_drc -file [file join $dir drc.rpt]; report_clock_interaction -file [file join $dir interactions.rpt]
    report_clocks -file [file join $dir clocks.rpt]; report_bus_skew -file [file join $dir bus-skew.rpt]
    report_pulse_width -file [file join $dir pulse-width.rpt]; report_methodology -file [file join $dir methodology.rpt]
    report_utilization -hierarchical -file [file join $dir utilization.rpt]
}
proc save_boundary {cmd op} {
    if {$op ne {enter}} {error {bad trace}}
    if {$cmd eq {power_opt_design} && $::stage eq {place}} {set file placed_after_physopt.dcp
    } elseif {$cmd eq {phys_opt_design -directive Explore} && $::stage eq {place}} {set file placed_before_physopt.dcp
    } elseif {$cmd eq {phys_opt_design -directive Explore} && $::stage eq {route} && [file isfile [file join $::wrkdir routed_before_physopt.dcp]]} {
        reports [file join $::wrkdir review-pre-final]; puts PAIR_PRE_FINAL_REPORTS; return
    } else {error {unexpected implementation sequence}}
    write_checkpoint [file join $::wrkdir $file]; puts "PAIR_SAVED=$file"
}
proc same_inputs {raw root} {
    # These are Windows paths on one filesystem. Inventory enumeration is not
    # compile order; compare its multiset AND the unchanged ordered compile list.
    foreach field {1 5 8} {
        set paths {}; foreach n [lindex $raw $field] {
            set n [string tolower [file normalize $n]]; set prefix [string tolower [file normalize $root]]/
            if {[string first $prefix $n]==0} {set n @run/[string range $n [string length $prefix] end]}
            lappend paths $n
        }
        if {$field==1} {set paths [lsort $paths]}; lset raw $field $paths
    }
    return $raw
}
proc full_synth {cmd op} {
    if {$cmd ne {synth_design -top VCU118FPGATestHarness -flatten_hierarchy rebuilt}} {error {different synthesis command}}
    set f [open [file join $::initref project-state.tcldata] r]; set wanted [same_inputs [read $f] $::initref]; close $f
    if {[same_inputs [design_inputs] $::run] ne $wanted} {error {fresh physical project differs from approved ordered project}}
    puts PAIR_FULL_ORDER_VERIFIED; if {$::mode eq {verify-fresh}} {close_project; puts PAIR_INDEPENDENT_FRESH_SETUP_MATCHED; exit 0}
}
proc forbid_bit {cmd op} {return -code error -errorcode {PAIR REVIEW} {bitstream disabled until separate signoff}}
if {$mode eq {check}} {
    cd $run; open_project [file join $run $top.xpr]
    set f [open [file join $run project-state.tcldata] r];set wanted [same_inputs [read $f] $run];close $f
    if {[same_inputs [design_inputs] $run] ne $wanted} {error {reopened project or compile order differs; use fresh full flow}}
    puts PAIR_PROJECT_REOPEN_VERIFIED; close_project; exit 0
}
if {($mode in {full verify-fresh} && $argc!=4) || ($mode eq {init} && $argc!=3) || $mode ni {init full verify-fresh} || [file exists $run]} {error {fresh project required}}
if {$mode eq {init}} {trace add execution synth_design enter ready} else {
    set initref [file normalize $initref]
    if {![file isfile [file join $initref project-state.tcldata]]} {error {missing approved project}}
    trace add execution synth_design enter full_synth
    trace add execution phys_opt_design enter save_boundary
    trace add execution power_opt_design enter save_boundary
    trace add execution write_bitstream enter forbid_bit
}
set argv [list [file join $kit sources.f] $scriptdir $run]; set argc 3
if {[catch {source [file join $kit implement.tcl]} msg opts]} {
    if {$msg eq {timing violation} && [file isfile [file join $wrkdir post_route.dcp]]} {
        reports [file join $wrkdir review-final]; puts PAIR_FINAL_TIMING_FAILED_NO_BIT; return -options $opts $msg
    }
    if {[dict get $opts -errorcode] ne {PAIR REVIEW}} {return -options $opts $msg}
    if {![file isfile [file join $wrkdir post_route.dcp]]} {error {final checkpoint missing}}
    reports [file join $wrkdir review-final]; puts PAIR_REPORTS_COLLECTED_REVIEW_REQUIRED_NO_BIT
} else {error {unexpected implementation completion}}
