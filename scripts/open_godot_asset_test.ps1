param(
    [string]$AssetPath,
    [Parameter(Mandatory=$true)][string]$GodotExecutable,
    [string]$OutputRoot = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Asset Assistant Godot Tests'),
    [string]$InitialDirectory,
    [switch]$NoLaunch
)
$ErrorActionPreference = 'Stop'
$interactive = -not $AssetPath
try {
    if ($interactive) {
        Add-Type -AssemblyName System.Windows.Forms
        $picker = New-Object System.Windows.Forms.OpenFileDialog
        $picker.Title = 'Choose an Asset Assistant GLB to test in Godot'
        $picker.Filter = 'Embedded glTF model (*.glb)|*.glb'
        if ($InitialDirectory -and (Test-Path -LiteralPath $InitialDirectory)) { $picker.InitialDirectory = $InitialDirectory }
        try {
            if ($picker.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { return }
            $AssetPath = $picker.FileName
        } finally { $picker.Dispose() }
    }
    $AssetPath = (Resolve-Path -LiteralPath $AssetPath).Path
    if ([IO.Path]::GetExtension($AssetPath) -ine '.glb') { throw 'Select an embedded .glb export.' }
    if (-not (Test-Path -LiteralPath $GodotExecutable -PathType Leaf)) { throw 'Godot executable was not found.' }
    $console = Join-Path (Split-Path $GodotExecutable -Parent) ([IO.Path]::GetFileNameWithoutExtension($GodotExecutable) + '_console.exe')
    if (-not (Test-Path -LiteralPath $console)) { $console = $GodotExecutable }
    $version = & $console --version
    if ($LASTEXITCODE -ne 0 -or ($version -join "`n") -notmatch '^4\.7\.2\.stable\.mono') { throw 'This launcher requires Godot 4.7.2 .NET (Mono).' }
    # Read the GLB header and JSON before creating a project. External resources
    # are deliberately rejected: this launcher copies one self-contained export.
    $stream = [IO.File]::OpenRead($AssetPath)
    $reader = New-Object IO.BinaryReader($stream)
    try {
        if ($reader.ReadUInt32() -ne 0x46546C67 -or $reader.ReadUInt32() -ne 2) { throw 'Not a glTF 2 GLB.' }
        if ($reader.ReadUInt32() -ne $stream.Length) { throw 'GLB file length does not match its header.' }
        $jsonLength = $reader.ReadUInt32()
        if ($jsonLength -gt 64MB -or $jsonLength -gt ($stream.Length - 20) -or $reader.ReadUInt32() -ne 0x4E4F534A) { throw 'Invalid GLB JSON chunk.' }
        $gltf = [Text.Encoding]::UTF8.GetString($reader.ReadBytes($jsonLength)) | ConvertFrom-Json
        foreach ($resource in @($gltf.buffers) + @($gltf.images)) {
            if ($resource.uri -and $resource.uri -notmatch '^data:') { throw 'This GLB has external resources. Export an embedded GLB before using this launcher.' }
        }
    } finally { $reader.Dispose(); $stream.Dispose() }
    $template = Join-Path $PSScriptRoot 'godot_asset_viewer'
    foreach ($file in @('project.godot','model_test.tscn','viewer.gd')) {
        if (-not (Test-Path -LiteralPath (Join-Path $template $file))) { throw "Missing viewer template: $file" }
    }
    $safeName = [regex]::Replace([IO.Path]::GetFileNameWithoutExtension($AssetPath), '[^a-zA-Z0-9_-]', '_')
    if ($safeName.Length -gt 60) { $safeName = $safeName.Substring(0,60) }
    $project = Join-Path $OutputRoot ($safeName + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8))
    New-Item -ItemType Directory -Path (Join-Path $project 'Assets') -Force | Out-Null
    foreach ($file in @('project.godot','model_test.tscn','viewer.gd')) { Copy-Item -LiteralPath (Join-Path $template $file) -Destination $project }
    $target = Join-Path $project 'Assets\model.glb'
    Copy-Item -LiteralPath $AssetPath -Destination $target
    $sourceHash = (Get-FileHash -LiteralPath $AssetPath -Algorithm SHA256).Hash
    if ($sourceHash -ne (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash) { throw 'Copied model hash mismatch.' }
    [ordered]@{source=$AssetPath;sha256=$sourceHash;godot=($version -join '').Trim();created=(Get-Date).ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $project 'source.json') -Encoding utf8
    $importLog = Join-Path $project 'import.log'
    $importError = Join-Path $project 'import-errors.log'
    $process = Start-Process -FilePath $console -ArgumentList ('--headless --editor --path "{0}" --import' -f $project) -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput $importLog -RedirectStandardError $importError
    if ($process.ExitCode -ne 0 -or (Select-String -LiteralPath $importError -Pattern 'SCRIPT ERROR:|ERROR:' -Quiet)) { throw "Godot import failed. See $importLog and $importError" }
    $runLog = Join-Path $project 'startup.log'
    $runError = Join-Path $project 'startup-errors.log'
    $process = Start-Process -FilePath $console -ArgumentList ('--headless --path "{0}" --quit-after 60' -f $project) -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput $runLog -RedirectStandardError $runError
    if ($process.ExitCode -ne 0 -or (Select-String -LiteralPath $runError -Pattern 'SCRIPT ERROR:|ERROR:' -Quiet) -or -not (Select-String -LiteralPath $runLog -Pattern 'ASSET_VIEWER_READY' -Quiet)) { throw "Viewer startup failed. See $runLog and $runError" }
    @"
# Asset Assistant model test

Source: $AssetPath
SHA-256: $sourceHash

Open project.godot in Godot 4.7.2 .NET and press F5.
Buttons are generated from the imported animation clips. Static models need no clips.
Left/right arrows orbit; mouse wheel zooms; Pause / Resume controls playback.
Clips loop in the viewer. Import settings otherwise use Godot defaults.
Import and startup logs are saved beside this file. This smoke check is not visual acceptance.
The source export was copied and remains at its original location.
Each launcher invocation creates a separate project; existing tests are not overwritten.
"@ | Set-Content -LiteralPath (Join-Path $project 'README.md') -Encoding utf8
    if (-not $NoLaunch) {
        Start-Process -FilePath $GodotExecutable -ArgumentList ('--editor --path "{0}" res://model_test.tscn' -f $project)
        Start-Process -FilePath $GodotExecutable -ArgumentList ('--path "{0}"' -f $project)
    }
    Write-Output $project
} catch {
    if ($interactive) {
        Add-Type -AssemblyName System.Windows.Forms
        [void][System.Windows.Forms.MessageBox]::Show($_.Exception.Message, 'Godot model test failed')
    }
    throw
}
