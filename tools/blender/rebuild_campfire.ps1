#requires -Version 5.1
<#
.SYNOPSIS
  Rebuild the Pinewood Nights campfire background (Blender render + Python post).

.DESCRIPTION
  1. Blender (headless, Eevee): build the procedural scene, save assets/ambient/campfire_scene.blend,
     render 96 loop frames (1350x900) + poster & dusk stills (2160x1440) into .tmp/campfire/.
  2. Python (numpy + Pillow): post-process to
       assets/ambient/campfire_loop.webp   (900x600, 96 frames, 12 fps, 8 s seamless)
       assets/ambient/campfire_poster.png  (1440x960)
       assets/ambient/campfire_dusk.png    (1440x960)
       assets/ambient/campfire_loop.gif    (600x400 preview)
       .tmp/campfire/contact_sheet.jpg + qa.json
  Paths can be overridden with the env vars BLENDER_EXE and CAMPFIRE_PYTHON.
#>
param(
    [switch]$PostOnly,
    [switch]$RenderOnly,
    [int]$LoopSamples = 44,
    [int]$StillSamples = 96
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$build = Join-Path $root 'tools\blender\build_campfire.py'
$post = Join-Path $root 'tools\blender\postprocess_campfire.py'

if ($env:BLENDER_EXE) { $blender = $env:BLENDER_EXE } else { $blender = 'D:\blender\blender.exe' }
if (-not (Test-Path $blender)) { throw "Blender not found at '$blender'. Set BLENDER_EXE." }

$cands = @(
    $env:CAMPFIRE_PYTHON,
    'C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe',
    'python'
) | Where-Object { $_ }
$py = $null
foreach ($c in $cands) {
    try {
        $probe = Join-Path $env:TEMP 'campfire_py_probe.txt'
        & $c -c "import numpy, PIL; open(r'$probe','w').write('ok')" 2>$null | Out-Null
        if ((Test-Path $probe) -and ((Get-Content $probe -Raw).Trim() -eq 'ok')) { $py = $c; break }
    } catch { }
}
if (-not $py) { throw 'No Python with numpy + Pillow found. Set CAMPFIRE_PYTHON to a suitable python.exe.' }
Write-Host "[rebuild] blender = $blender"
Write-Host "[rebuild] python  = $py"

if (-not $PostOnly) {
    & $blender -b --factory-startup --python $build -- --mode all --loop-samples $LoopSamples --still-samples $StillSamples
    if ($LASTEXITCODE -ne 0) { throw "Blender render failed with exit code $LASTEXITCODE" }
}
if (-not $RenderOnly) {
    & $py $post --mode all
    if ($LASTEXITCODE -ne 0) { throw "Post-process failed with exit code $LASTEXITCODE" }
}
Write-Host '[rebuild] done.'
