# Build dist\PerfFloat.exe (one file, no console) with PyInstaller from .venv, with the
# icon of assets\perffloat.ico and the version of pyproject.toml in its file properties.
# Purpose: the one build command of STACK.md, runnable from any folder.
# Run: powershell -ExecutionPolicy Bypass -File scripts\build.ps1
# -Out <folder> builds there instead of dist (the tests use build\test-dist: the owner's copy
# runs from dist, and Windows locks a running .exe, ISS-084).
param([string]$Out = "dist")
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$version = & .venv\Scripts\python -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"
if ($LASTEXITCODE -ne 0) {
    Write-Error "cannot read the version from pyproject.toml (exit $LASTEXITCODE)"
    exit 1
}
# Windows wants four numbers: 0.1.0 -> 0, 1, 0, 0
$numbers = ((($version -split '\.') + @('0', '0', '0', '0'))[0..3]) -join ', '
New-Item -ItemType Directory -Force build | Out-Null
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($numbers), prodvers=($numbers), mask=0x3f, flags=0x0,
    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', 'PerfFloat'),
      StringStruct('FileVersion', '$version'),
      StringStruct('InternalName', 'PerfFloat'),
      StringStruct('OriginalFilename', 'PerfFloat.exe'),
      StringStruct('ProductName', 'PerfFloat'),
      StringStruct('ProductVersion', '$version')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@ | Set-Content -Encoding Ascii build\version.txt

& .venv\Scripts\python -m PyInstaller --onefile --noconsole --name PerfFloat --paths src --distpath $Out `
    --icon assets\perffloat.ico --version-file build\version.txt src\perffloat\__main__.py
if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller failed (exit $LASTEXITCODE)"
    exit 1
}

$exe = Get-Item (Join-Path $Out "PerfFloat.exe")
Write-Output ("Built {0} ({1:N1} MB), version {2}" -f $exe.FullName, ($exe.Length / 1MB), $version)
