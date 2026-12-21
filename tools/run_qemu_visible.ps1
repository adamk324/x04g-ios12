# Launch QEMU in a visible console window with the guest serial console on
# stdio, so the boot output can be watched on screen.
#
# Usage: .\run_qemu_visible.ps1 -Bin ..\out\hello_pl011.bin -Addr 0x80000
param(
  [Parameter(Mandatory = $true)][string]$Bin,
  [string]$Addr = "0x80000",
  [string]$Machine = "raspi3b",
  [string]$Cpu = "cortex-a53",
  [int]$MemM = 1024,
  [string]$Smp = "4",
  [string]$RamBin = "",
  [string]$RamAddr = "0x10000000",
  [string]$Extra = ""
)
$qemu = "C:\Program Files\qemu\qemu-system-aarch64.exe"
$binFull = (Resolve-Path $Bin).Path
$out = Join-Path (Split-Path $PSScriptRoot -Parent) "out"
New-Item -ItemType Directory -Force $out | Out-Null
$cmdFile = Join-Path $out "run_visible.cmd"
$ramLoader = ""
if ($RamBin) {
  $ramFull = (Resolve-Path $RamBin).Path
  $ramLoader = "-device loader,file=$ramFull,addr=$RamAddr,force-raw=on"
}
$lines = @(
  "@echo off",
  "title QEMU X04G - $Bin",
  "`"$qemu`" -M $Machine -cpu $Cpu -smp $Smp -m ${MemM}M -display none -serial stdio -device loader,file=$binFull,addr=$Addr,force-raw=on $ramLoader -device loader,addr=$Addr,cpu-num=0 -no-reboot $Extra",
  "echo.",
  "echo QEMU exited.",
  "pause"
)
Set-Content -Path $cmdFile -Value $lines -Encoding ascii
Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "`"$cmdFile`""
Write-Output "launched: $cmdFile"
