# Unit checks for timing-pair physical flow controls (no Vivado, network or FPGA).
if {$argc} {error {no arguments expected}}
set src [file join [file dirname [file normalize [info script]]] implement-mega-timing-pair.tcl]
set f [open $src r]; set chunk {}; set taken {}
while {[gets $f line]>=0} {
    append chunk $line \n; if {![info complete $chunk]} continue
    if {[regexp {^\s*proc (same_inputs|save_boundary|forbid_bit) } $chunk -> name]} {eval $chunk; lappend taken $name}
    set chunk {}
}; close $f
if {[lsort $taken] ne {forbid_bit same_inputs save_boundary}} {error {unexpected helper set}}
proc demand {ok label} {if {!$ok} {error $label}}
set a [file normalize alpha];set b [file normalize beta]
proc fixture {d} {return [list sources_1 [list $d/c.sv $d/a.sv $d/b.sv] {} {} constrs_1 [list $d/board.xdc $d/cpu.sdc] xcvu9p {harnessSysPLL vcu118mig} [list $d/b.sv $d/a.sv $d/c.sv]]}
set known [same_inputs [fixture $a] $a];set ok [fixture $b];lset ok 1 [lreverse [lindex $ok 1]]
demand [expr {$known eq [same_inputs $ok $b]}] {fresh root and unordered file inventory not recognized}
foreach field {1 5 7 8} {set changed $ok;set old [lindex $changed $field];if {$field==1} {lset changed $field [lreplace $old 0 0]} else {lset changed $field [lreverse $old]};demand [expr {$known ne [same_inputs $changed $b]}] "accepted change to field $field"}
set wrkdir $a;set stage place;set writes {};proc write_checkpoint {p} {lappend ::writes [file tail $p]}
save_boundary {phys_opt_design -directive Explore} enter;save_boundary {power_opt_design} enter
demand [expr {$writes eq {placed_before_physopt.dcp placed_after_physopt.dcp}}] {missing checkpoint between implementation stages}
set stage route;demand [catch {save_boundary {phys_opt_design -directive Explore} enter}] {accepted absent routed checkpoint}
demand [catch {save_boundary {phys_opt_design -directive Quick} enter}] {accepted wrong directive}
proc write_bitstream {args} {error {unexpected tool call}}
trace add execution write_bitstream enter forbid_bit
set refused [catch {write_bitstream unused.bit} msg opts]
demand [expr {$refused && [dict get $opts -errorcode] eq {PAIR REVIEW}}] {bit generation was not isolated by the review gate}
puts PASS_TIMING_PAIR_FLOW_CONTROLS
