#requires -Version 7.0
[CmdletBinding()]
param([string]$OutputDirectory = (Join-Path $PSScriptRoot '.build'))

$ErrorActionPreference = 'Stop'

function Find-PythonExecutable([string]$RepoRoot) {
    $configured = $env:QUOTA_TRAY_PYTHON
    if (-not [string]::IsNullOrWhiteSpace($configured)) {
        if (-not [IO.Path]::IsPathFullyQualified($configured) -or -not [IO.File]::Exists($configured)) {
            throw 'QUOTA_TRAY_PYTHON 必须指向现有 Python 解释器的绝对路径。'
        }
        return [IO.Path]::GetFullPath($configured)
    }

    $venvPython = Join-Path $RepoRoot '.venv/Scripts/python.exe'
    if ([IO.File]::Exists($venvPython)) { return $venvPython }

    $cwd = [IO.Path]::TrimEndingDirectorySeparator($ExecutionContext.SessionState.Path.CurrentFileSystemLocation.ProviderPath)
    foreach ($entry in ($env:PATH -split [IO.Path]::PathSeparator)) {
        $directory = $entry.Trim().Trim('"')
        if (-not [IO.Path]::IsPathFullyQualified($directory)) { continue }
        try { $directory = [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($directory)) }
        catch [ArgumentException] { continue }
        catch [NotSupportedException] { continue }
        catch [IO.PathTooLongException] { continue }
        if ($directory -eq $cwd) { continue }
        $candidate = [IO.Path]::Combine($directory, 'python.exe')
        if ([IO.File]::Exists($candidate)) { return $candidate }
    }
}

$outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$python = Find-PythonExecutable $repoRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw '需要 Windows 自带的 64 位 .NET Framework C# 编译器。'
}

$sdkVersion = '1.0.4370.26'
$sdkHash = '1C0DACAC84B70109B3FD42F90C53A0BA942ABC3A87590D7A4E0CCD86E4A06CF4'
$cache = Join-Path $PSScriptRoot '.build'
$packageName = "microsoft.web.webview2.$sdkVersion.nupkg"
$package = Join-Path $cache $packageName
[void][IO.Directory]::CreateDirectory($cache)
[void][IO.Directory]::CreateDirectory($outputPath)

if (-not [IO.File]::Exists($package)) {
    $download = "$package.$([guid]::NewGuid().ToString('N')).download"
    try {
        $url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$sdkVersion/$packageName"
        curl.exe --fail --silent --show-error --location --retry 2 --max-time 60 --output $download $url
        if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $download).Hash -ne $sdkHash) {
            throw 'WebView2 SDK 下载或校验失败。'
        }
        try { [IO.File]::Move($download, $package) }
        catch [IO.IOException] { if (-not [IO.File]::Exists($package)) { throw } }
    }
    finally {
        [IO.File]::Delete($download)
    }
}
if ((Get-FileHash -LiteralPath $package).Hash -ne $sdkHash) {
    throw "WebView2 SDK 缓存校验失败。请移除 $package 后重试。"
}

$archive = [IO.Compression.ZipFile]::OpenRead($package)
try {
    foreach ($entryPath in @('lib/net462/Microsoft.Web.WebView2.Core.dll', 'runtimes/win-x64/native/WebView2Loader.dll')) {
        $entry = $archive.GetEntry($entryPath)
        if ($null -eq $entry) { throw "WebView2 SDK $sdkVersion 缺少 $entryPath。" }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $outputPath $entry.Name), $true)
    }
}
finally {
    $archive.Dispose()
}

$core = Join-Path $outputPath 'Microsoft.Web.WebView2.Core.dll'
$exe = Join-Path $outputPath 'QuotaTray.exe'
$sources = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Sort-Object Name | ForEach-Object FullName)
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 "/out:$exe" "/r:$core" `
    /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll @sources
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$runtime = @{ repo_root = $repoRoot }
if ($python) { $runtime.python_executable = $python }
$runtime | ConvertTo-Json -Compress |
    Set-Content -LiteralPath (Join-Path $outputPath 'QuotaTray.runtime.json') -Encoding utf8
Write-Output $exe
