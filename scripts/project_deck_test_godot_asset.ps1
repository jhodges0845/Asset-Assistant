param([switch]$ValidateOnly)
$ErrorActionPreference = 'Stop'
$deckRoot = Split-Path $PSScriptRoot -Parent
$settings = Get-Content -LiteralPath (Join-Path $deckRoot 'tools.json') -Raw | ConvertFrom-Json
$launcher = Join-Path (Get-Location).Path 'scripts\open_godot_asset_test.ps1'
if (-not (Test-Path -LiteralPath $launcher)) { throw 'Model test launcher not found in the selected Asset Assistant repository.' }
if (-not (Test-Path -LiteralPath $settings.godotExecutable)) { throw 'Set godotExecutable in tools.json.' }
$initial = Join-Path $env:USERPROFILE 'OneDrive\Documents\BlenderExports'
if ($ValidateOnly) { "Verified model test launcher: $launcher"; return }
$arguments = '-NoProfile -STA -ExecutionPolicy Bypass -File "{0}" -GodotExecutable "{1}" -InitialDirectory "{2}"' -f $launcher, $settings.godotExecutable, $initial
Start-Process -FilePath powershell.exe -WindowStyle Hidden -ArgumentList $arguments
'Opened the GLB chooser. The separate launcher will import, validate, then open Godot. Errors appear in a dialog; Deck completion means the chooser was launched.'
'New tests are saved in Documents\Asset Assistant Godot Tests.'
