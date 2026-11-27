# Purpose: save a PNG of the PerfFloat window (or another one), to check how it looks.
# Usage: powershell -File scripts\capture.ps1 -Out shot.png [-Title PerfFloat] [-Class TkTopLevel]
#        the taskbar: -Class Shell_TrayWnd -Title ""
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$Title = "PerfFloat",
    [string]$Class = "TkTopLevel"
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class Win {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindow(string cls, string title);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
"@
# Physical pixels, so the rectangle is right on screens scaled above 100 %.
[Win]::SetProcessDPIAware() | Out-Null
# By class too: an Explorer window open on the PerfFloat folder has the same title (ISS-002).
# [NullString]: a plain $null would reach Win32 as "" and match no window.
if ($Title) { $hwnd = [Win]::FindWindow($Class, $Title) }
else { $hwnd = [Win]::FindWindow($Class, [NullString]::Value) }
$name = if ($Class -eq "TkTopLevel") { "Tk" } else { $Class }
if ($hwnd -eq [IntPtr]::Zero) {
    [Console]::Error.WriteLine("No $name window titled '$Title' is open.")
    exit 1
}
if ([Win]::IsIconic($hwnd)) {
    [Console]::Error.WriteLine("The window '$Title' is minimised: restore it, then capture again.")
    exit 1
}
$rect = New-Object Win+RECT
[Win]::GetWindowRect($hwnd, [ref]$rect) | Out-Null
$width = $rect.Right - $rect.Left
$height = $rect.Bottom - $rect.Top
if ($width -le 0 -or $height -le 0) {
    [Console]::Error.WriteLine("The window '$Title' has zero size ($width x $height): nothing to capture.")
    exit 1
}
$bitmap = New-Object System.Drawing.Bitmap $width, $height
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
try {
    $graphics.CopyFromScreen($rect.Left, $rect.Top, 0, 0, $bitmap.Size)
    $path = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine((Get-Location).Path, $Out))
    $bitmap.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
    Write-Output "Saved $path ($width x $height)"
}
finally {
    $graphics.Dispose()
    $bitmap.Dispose()
}
