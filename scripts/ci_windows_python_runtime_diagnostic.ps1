# SPDX-License-Identifier: GPL-3.0-or-later
# Metadata-only hosted Windows runtime diagnostic. No Python invocation, setup,
# account, ACL, file contents, target lookup, or filesystem write.
$ErrorActionPreference = 'Stop'
$script:Clock = [System.Diagnostics.Stopwatch]::StartNew()
$script:MaxEntries = 20000
$script:MaxDepth = 24
$script:Entries = 0
$script:Directories = 0
$script:Files = 0
$script:Reparse = 0
$script:RuntimeComplete = $false
$script:DirectoryFlag = [System.IO.FileAttributes]::Directory
$script:ReparseFlag = [System.IO.FileAttributes]::ReparsePoint

function Need([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw [System.InvalidOperationException]::new($Message) }
}

function Bound {
    Need ($script:Clock.Elapsed.TotalSeconds -lt 30) 'Runtime metadata wall bound exceeded'
    Need ($script:Entries -le $script:MaxEntries) 'Runtime metadata entry bound exceeded'
}

function Emit([string]$Label, $Data) {
    Write-Host "$Label $($Data | ConvertTo-Json -Compress -Depth 5)"
}

function LexicalLocal([string]$Path) {
    Need (-not [string]::IsNullOrEmpty($Path) -and $Path -match '^[A-Za-z]:\\') 'Local drive path required'
    # GetFullPath is lexical; never Resolve-Path or follow a link target.
    $full = [System.IO.Path]::GetFullPath($Path)
    Need ([string]::Equals($full.TrimEnd('\'), $Path.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) 'Noncanonical lexical path'
    return $full
}

function Attr([string]$Path) {
    Bound
    try {
        # Windows GetFileAttributes metadata describes the link itself. Every
        # ancestor is checked separately before querying a descendant.
        return [System.IO.File]::GetAttributes($Path)
    } catch {
        $inner = $_.Exception
        while ($null -ne $inner.InnerException) { $inner = $inner.InnerException }
        if ($inner -is [System.IO.FileNotFoundException] -or $inner -is [System.IO.DirectoryNotFoundException]) {
            return $null
        }
        throw [System.InvalidOperationException]::new('Metadata query failed')
    }
}

function Chain([string]$Path, [string]$Category, [bool]$FinalDirectory) {
    $full = LexicalLocal $Path
    $drive = [System.IO.Path]::GetPathRoot($full)
    $parts = @($full.Substring($drive.Length).Split('\', [StringSplitOptions]::RemoveEmptyEntries))
    $current = $drive
    for ($i = 0; $i -le $parts.Count; $i++) {
        Bound
        if ($i -gt 0) { $current = [System.IO.Path]::Combine($current, $parts[$i - 1]) }
        $attrs = Attr $current
        $final = ($i -eq $parts.Count)
        if ($null -eq $attrs) {
            Emit 'RUNTIME_CHAIN' @{ category=$Category; component_depth=$i; final=$final; state='absent' }
            return $false
        }
        $dir = (($attrs -band $script:DirectoryFlag) -ne 0)
        $reparse = (($attrs -band $script:ReparseFlag) -ne 0)
        if ($reparse) {
            # Do not query descendants, target paths, LinkTarget or file length.
            Emit 'RUNTIME_CHAIN' @{ category=$Category; component_depth=$i; final=$final; state='reparse'; directory=$dir; attributes=[int]$attrs }
            return $false
        }
        $wantDirectory = (-not $final -or $FinalDirectory)
        if ($dir -ne $wantDirectory) {
            Emit 'RUNTIME_CHAIN' @{ category=$Category; component_depth=$i; final=$final; state='unexpected_type'; directory=$dir; attributes=[int]$attrs }
            return $false
        }
        if ($final) {
            Emit 'RUNTIME_CHAIN' @{ category=$Category; component_depth=$i; final=$true; state='regular'; directory=$dir; attributes=[int]$attrs }
        }
    }
    return $true
}

function SafeRelative([string]$Relative) {
    # Relative names only from the exact public CPython cache. Reject odd names
    # instead of displaying arbitrary control characters or outside paths.
    $parts = @($Relative.Split('\', [StringSplitOptions]::RemoveEmptyEntries))
    Need ($parts.Count -gt 0 -and $parts.Count -le $script:MaxDepth) 'Unexpected runtime relative depth'
    foreach ($part in $parts) {
        Need ($part -ne '.' -and $part -ne '..' -and $part -match '^[A-Za-z0-9_.+@() -]{1,180}$' -and $part -notmatch '[. ]$') 'Unexpected runtime relative name'
    }
    return ($parts -join '/')
}

function ScanKnownRuntime([string]$Root, [string]$Directory, [int]$Depth) {
    Bound
    Need ($Depth -le $script:MaxDepth) 'Runtime metadata depth bound exceeded'
    $current = Attr $Directory
    Need ($null -ne $current -and ($current -band $script:DirectoryFlag) -ne 0 -and ($current -band $script:ReparseFlag) -eq 0) 'Runtime directory changed before enumeration'
    # One directory level only. Reparse leaves are never descended into.
    foreach ($entry in ([System.IO.DirectoryInfo]::new($Directory)).EnumerateFileSystemInfos()) {
        Bound
        $script:Entries++
        $full = $entry.FullName
        $prefix = $Root.TrimEnd('\') + '\'
        Need ($full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) 'Runtime entry escaped known lexical root'
        $relative = SafeRelative ($full.Substring($prefix.Length))
        $attrs = Attr $full
        Need ($null -ne $attrs) 'Runtime entry disappeared'
        $dir = (($attrs -band $script:DirectoryFlag) -ne 0)
        if (($attrs -band $script:ReparseFlag) -ne 0) {
            $script:Reparse++
            Emit 'RUNTIME_REPARSE' @{ path=$relative; depth=$Depth+1; directory=$dir; attributes=[int]$attrs }
            continue
        }
        if ($dir) {
            $script:Directories++
            ScanKnownRuntime $Root $full ($Depth+1)
        } else {
            $script:Files++
            # Metadata counts only; do not read contents or lengths.
        }
    }
}

try {
    Need ($env:GITHUB_ACTIONS -eq 'true' -and $env:GITHUB_EVENT_NAME -eq 'pull_request' -and $env:GITHUB_REF -eq 'refs/pull/452/merge' -and $env:RUNNER_ENVIRONMENT -eq 'github-hosted' -and $env:RUNNER_OS -eq 'Windows' -and $env:GITHUB_REPOSITORY -eq 'jhodges0845/Asset-Assistant') 'Exact hosted PR452 metadata diagnostic required'
    Need ($env:GITHUB_SHA -match '^[0-9a-f]{40}$') 'Exact checkout merge identity unavailable'
    $cache = LexicalLocal $env:RUNNER_TOOL_CACHE
    Need ([string]::Equals($cache.TrimEnd('\'), 'C:\hostedtoolcache\windows', [StringComparison]::OrdinalIgnoreCase)) 'Known hosted runtime cache root unavailable'
    $runtime = [System.IO.Path]::Combine($cache, 'Python', '3.12.10', 'x64')
    $runtimeChain = Chain $runtime 'known_python_3.12.10_x64_root' $true
    if ($runtimeChain) {
        $python = [System.IO.Path]::Combine($runtime, 'python.exe')
        [void](Chain $python 'known_python_executable' $false)
        ScanKnownRuntime $runtime $runtime 0
        $script:RuntimeComplete = $true
    }
    $system = LexicalLocal $env:SystemRoot
    $icacls = [System.IO.Path]::Combine($system, 'System32', 'icacls.exe')
    $icaclsChain = Chain $icacls 'known_system_icacls' $false
    $runnerTemp = LexicalLocal $env:RUNNER_TEMP
    $tempChain = Chain $runnerTemp 'known_runner_temp' $true
    Bound
    Emit 'RUNTIME_SUMMARY' @{ head=$env:GITHUB_SHA; runtime='Python/3.12.10/x64'; runtime_root_regular=$runtimeChain; runtime_inventory_complete=$script:RuntimeComplete; regular_directories=$script:Directories; regular_files=$script:Files; reparse_entries=$script:Reparse; entries=$script:Entries; icacls_chain_regular=$icaclsChain; temp_chain_regular=$tempChain; traversal_through_reparse=$false; account_creation=$false; filesystem_write=$false; contents_read=$false }
    Write-Host 'RUNTIME_DIAGNOSTIC_COMPLETE metadata_only=True account_creation=False'
} catch {
    # Never print raw exceptions that could disclose absolute paths or targets.
    Write-Host 'RUNTIME_DIAGNOSTIC_HELD metadata inspection unsupported or bounded condition failed'
    exit 1
}
