#Requires -Version 7.2
[CmdletBinding()]
param([string]$Destination = (Join-Path $PSScriptRoot ('artifacts\desk-' + (Get-Date -Format yyyyMMdd-HHmmss))))

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or [Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64') {
    throw 'Windows x64와 PowerShell 7을 사용하세요.'
}
$root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
if ($root -notmatch '^[a-z]:\\' -or $root.Substring(2).Contains(':') -or
    [IO.DriveInfo]::new([IO.Path]::GetPathRoot($root)).DriveType -eq 'Network') { throw '로컬 폴더를 지정하세요.' }
for ($p = $root; $p; $p = [IO.Path]::GetDirectoryName($p)) {
    if (Test-Path -LiteralPath $p) {
        $entry = Get-Item -LiteralPath $p -Force
        if ($p -eq $root -or $entry.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
            throw '새 로컬 폴더가 필요합니다. 기존 폴더나 연결 경로를 사용할 수 없습니다.'
        }
    }
}
$stage = [IO.Directory]::CreateDirectory((Join-Path $root 'staging')).FullName
$work = Join-Path $root 'build'
$install = Join-Path $root 'GroundMotionDesk'
$archive = Join-Path $root 'GroundMotionDesk-win-x64.zip'
Push-Location -LiteralPath $PSScriptRoot
try {
    $publish = @('publish','src/Studio.Host/Studio.Host.csproj','-c','Release','-r','win-x64',
        '--self-contained','true','-o',$stage,'-m:1','-p:RestoreLockedMode=true',"-p:ArtifactsPath=$work",
        '-p:DebugType=None','-p:DebugSymbols=false','-p:CopyOutputSymbolsToPublishDirectory=false',"-p:PathMap=$PSScriptRoot=/_/")
    & dotnet @publish
    if ($LASTEXITCODE) { throw "빌드 실패 ($LASTEXITCODE)" }

    $runtime = (Get-Content -LiteralPath "$stage\GroundMotionDesk.runtimeconfig.json" -Raw | ConvertFrom-Json).runtimeOptions.includedFrameworks |
        Where-Object name -eq 'Microsoft.NETCore.App'
    $assets = Get-Content -LiteralPath "$work\obj\Studio.Host\project.assets.json" -Raw | ConvertFrom-Json -AsHashtable -Depth 100
    $framework = $assets.packageFolders.Keys | ForEach-Object {
        Join-Path $_ "microsoft.netcore.app.runtime.win-x64/$($runtime.version)"
    } | Where-Object { Test-Path -LiteralPath (Join-Path $_ 'LICENSE.TXT') } | Select-Object -First 1
    if (!$framework) { throw '런타임 고지를 찾을 수 없습니다.' }

    # Only explicitly selected guides, notices and anonymous samples can leave the source folder.
    foreach ($relative in @(
        'README.md','docs/WORKFLOWS.md','docs/ENGINEERING.md','docs/FRONTEND_INTENT.md','docs/REAL_DATA.md',
        'contracts/studio-v1.schema.json','examples/README.md','examples/field.csv',
        'examples/network/timeseries.h5','examples/network/maskTempCoh.h5','examples/network/temporalCoherence.h5',
        'examples/network/numInvIfgram.h5','examples/network/inputs/ifgramStack.h5',
        'notices/README.md','notices/MintPy-LICENSE.txt','notices/ExcelDataReader.md',
        'notices/gdal.netcore.md','notices/NetTopologySuite.md','notices/PureHDF.md'
    )) {
        $item = Get-Item -LiteralPath $relative -Force
        if ($item.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) { throw "연결된 파일 제외 필요 $relative" }
        $target = Join-Path $stage $relative
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
        [IO.File]::Copy($item.FullName, $target)
    }
    foreach ($name in 'LICENSE.TXT','THIRD-PARTY-NOTICES.TXT') {
        [IO.File]::Copy((Join-Path $framework $name), (Join-Path $stage "notices/DotNet-$name"))
    }
    if (Get-ChildItem -LiteralPath $stage -Recurse -Force -File -Filter '*.pdb') { throw '디버그 파일이 포함됐습니다.' }
    $candidate = "$archive.partial"
    [IO.Compression.ZipFile]::CreateFromDirectory($stage, $candidate)
    $hash = (Get-FileHash -LiteralPath $candidate).Hash
    [IO.Compression.ZipFile]::ExtractToDirectory($candidate, $install)
    $original = @(Get-ChildItem -LiteralPath $stage -Recurse -File -Force)
    if ($original.Count -ne @(Get-ChildItem -LiteralPath $install -Recurse -File -Force).Count) { throw '파일 개수가 다릅니다.' }
    foreach ($file in $original) {
        $copy = Join-Path $install ([IO.Path]::GetRelativePath($stage, $file.FullName))
        if ((Get-FileHash -LiteralPath $copy).Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash) { throw "파일 변형 $copy" }
    }
    $exe = Join-Path $install 'GroundMotionDesk.exe'
    $schema = (& $exe --schema) -join [char]10
    if ($LASTEXITCODE -or ($schema + [char]10) -cne [IO.File]::ReadAllText("$install\contracts\studio-v1.schema.json").ReplaceLineEndings([string][char]10)) {
        throw '호출 규격 불일치'
    }
    & $exe check
    if ($LASTEXITCODE -or $hash -ne (Get-FileHash -LiteralPath $candidate).Hash) { throw '배포본 검사 실패' }
    "$($hash.ToLowerInvariant())  $([IO.Path]::GetFileName($archive))" | Set-Content -LiteralPath "$archive.sha256" -Encoding ascii
    [IO.File]::Move($candidate, $archive)
    Write-Host "배포본 $archive"
} finally { Pop-Location }
