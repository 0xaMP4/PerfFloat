# Measure CPU and memory of the running PerfFloat .exe (bootloader and program added up),
# sampled once a second, against R20: CPU < 1 % of the PC, memory <= 80 MB.
# Purpose: the R20 measure of the real program (S14a). Start the .exe first.
# Run, in PowerShell opened in the folder holding this file (a copy next to the .exe works too):
#   powershell -ExecutionPolicy Bypass -File .\measure.ps1 [-Seconds 300] [-Name PerfFloat]
# From the project folder: powershell -ExecutionPolicy Bypass -File scripts\measure.ps1
param([int]$Seconds = 300, [string]$Name = "PerfFloat")
$ErrorActionPreference = "Stop"

$procs = @(Get-Process -Name $Name -ErrorAction SilentlyContinue)
if ($procs.Count -eq 0) {
    Write-Error "no $Name process is running: start the .exe first"
    exit 1
}
Write-Output ("Measuring {0} {1} processes for {2} s, once a second..." -f $procs.Count, $Name, $Seconds)

$cpuStart = 0.0
foreach ($p in $procs) { $cpuStart += $p.TotalProcessorTime.TotalSeconds }
$clock = [Diagnostics.Stopwatch]::StartNew()
$peakSet = 0
$peakPrivate = 0
while ($true) {
    $set = 0
    $private = 0
    $cpuNow = 0.0
    foreach ($p in $procs) {
        $p.Refresh()
        if ($p.HasExited) {
            Write-Error "$Name (pid $($p.Id)) stopped during the measure"
            exit 1
        }
        $set += $p.WorkingSet64
        $private += $p.PrivateMemorySize64
        $cpuNow += $p.TotalProcessorTime.TotalSeconds
    }
    $elapsed = $clock.Elapsed.TotalSeconds
    $peakSet = [Math]::Max($peakSet, $set)
    $peakPrivate = [Math]::Max($peakPrivate, $private)
    if ($elapsed -ge $Seconds) { break }
    Start-Sleep -Seconds 1
}

$cpuUsed = $cpuNow - $cpuStart
$cpuPercent = $cpuUsed / ($elapsed * [Environment]::ProcessorCount) * 100
$setMB = $peakSet / 1MB
Write-Output ("CPU: {0:N2} % of the PC ({1:N1} s of CPU in {2:N0} s, {3} logical CPUs)" -f $cpuPercent, $cpuUsed, $elapsed, [Environment]::ProcessorCount)
Write-Output ("Memory peak: {0:N1} MB working set, {1:N1} MB private (all processes added)" -f $setMB, ($peakPrivate / 1MB))
$verdict = if ($cpuPercent -lt 1 -and $setMB -le 80) { "PASS" } else { "FAIL" }
Write-Output "R20 (CPU < 1 %, memory <= 80 MB): $verdict"
