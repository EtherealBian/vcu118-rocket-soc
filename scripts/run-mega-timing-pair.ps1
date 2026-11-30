[CmdletBinding()] param(
 [Parameter(Mandatory)][string]$Base, [Parameter(Mandatory)][string]$Backend,
 [Parameter(Mandatory)][string]$Candidate, [Parameter(Mandatory)][string]$Prepared,
 [Parameter(Mandatory)][string]$Run, [Parameter(Mandatory)][string]$DriverDir,
 [Parameter(Mandatory)][string]$Vivado, [int]$ReferencePid=0,
 [ValidateRange(1,168)][int]$MaximumQueueHours=48
)
# One serial build, not a recurring task. Never interrupt another Vivado process.
$ErrorActionPreference='Stop'; $enc=[Text.UTF8Encoding]::new($false)
$Base=(Resolve-Path -LiteralPath $Base).Path; $Backend=(Resolve-Path -LiteralPath $Backend).Path
$Candidate=(Resolve-Path -LiteralPath $Candidate).Path; $Prepared=(Resolve-Path -LiteralPath $Prepared).Path
$Vivado=(Resolve-Path -LiteralPath $Vivado).Path; $Run=[IO.Path]::GetFullPath($Run); $DriverDir=[IO.Path]::GetFullPath($DriverDir)
if ((Test-Path -LiteralPath $Run) -or (Test-Path -LiteralPath $DriverDir)) {throw 'build and driver directories must be new'}
foreach ($p in @($Candidate,$Prepared,$Base,$Backend,$DriverDir,$Run)) {foreach($q in @($DriverDir,$Run)) {if ($p -ne $q -and ($q.StartsWith($p+'\',[StringComparison]::OrdinalIgnoreCase) -or $p.StartsWith($q+'\',[StringComparison]::OrdinalIgnoreCase))) {throw 'overlapping input or output paths'}}}
if($Run -eq $DriverDir -or $Vivado -notlike '*\vivado.bat'){throw 'bad run location or tool'}
$logDir=(New-Item -ItemType Directory -Path $DriverDir -ErrorAction Stop).FullName
$lock=[IO.File]::Open((Join-Path $logDir 'worker.lock'),[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
function Note([string]$s) {[IO.File]::AppendAllText((Join-Path $logDir 'progress.txt'),("{0} {1}`n" -f [DateTimeOffset]::Now.ToString('o'),$s),$enc)}
function Review {
 $text=(& python -B (Join-Path $PSScriptRoot 'review-mega-timing-project.py') $Base $Backend $Candidate $Prepared) -join "`n"
 if($LASTEXITCODE -ne 0) {throw 'preflight rejected physical inputs'}; [void]($text|ConvertFrom-Json); return $text
}
$impl=Join-Path $PSScriptRoot 'implement-mega-timing-pair.tcl';$deadline=[DateTime]::UtcNow.AddHours($MaximumQueueHours)
try {
 $proof=Review; [IO.File]::WriteAllText((Join-Path $logDir 'admission.json'),$proof+"`n",$enc)
 if ($ReferencePid) {
   $p=Get-Process -Id $ReferencePid -ErrorAction Stop; $owner=Get-CimInstance Win32_Process -Filter "ProcessId=$ReferencePid"
   if ($p.ProcessName -ne 'vivado' -or ($owner.CommandLine -notmatch 'resume-mega-recovery-opt\.tcl' -and $owner.CommandLine -notmatch 'inspect-mega-saved-placement\.tcl.+-tclargs\s+capture\s+\S*placed_before_physopt\.dcp(?:\s|$)')) {throw 'PID is not the specified whole-design reference'}
   Note 'WAIT_REFERENCE'; while (!$p.WaitForExit(30000)) {if ([DateTime]::UtcNow -ge $deadline){throw 'reference wait timed out'}}
 }
 Note 'WAIT_CAPACITY'; $ok=0
 while ($ok -lt 3) {
   if ([DateTime]::UtcNow -ge $deadline){throw 'capacity wait timed out'}
   $mem=Get-CimInstance Win32_OperatingSystem
   if ($mem.FreePhysicalMemory -ge (12*1024*1024) -and $mem.FreeVirtualMemory -ge (18*1024*1024)) {$ok++} else {$ok=0}
   if($ok -lt 3){Start-Sleep -Seconds 15}
 }
 if ((Review) -cne $proof -or (Test-Path -LiteralPath $Run)){throw 'changed inputs or run during queue wait'}
 Note 'START_PHYSICAL';Push-Location -LiteralPath $logDir
 try {
   & $Vivado -mode batch -log full.log -nojournal -source $impl -tclargs full $Candidate $Run $Prepared *> console.txt
   $rc=$LASTEXITCODE
 } finally {Pop-Location}
 if($rc -ne 0){throw "Vivado exited $rc; inspect the failing stage"}
 if (!(Select-String -LiteralPath (Join-Path $logDir 'full.log') -Pattern '^PAIR_REPORTS_COLLECTED_REVIEW_REQUIRED_NO_BIT$' -Quiet) -or !(Test-Path -LiteralPath (Join-Path $Run 'obj/post_route.dcp'))){throw 'final results missing'}
 Note 'FINISHED_OFFLINE_REVIEW_REQUIRED'
} catch {Note ('STOPPED: '+$_.Exception.Message);throw} finally {$lock.Dispose()}
