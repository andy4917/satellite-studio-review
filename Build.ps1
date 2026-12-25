#Requires -Version 7.2
[CmdletBinding()]
param(
    [string]$Destination = (Join-Path $PSScriptRoot ('artifacts\satsonar-' + (Get-Date -Format yyyyMMdd-HHmmss-fff))),
    [switch]$EngineOnly
)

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
$engine = Join-Path $stage 'engine'
$install = Join-Path $root 'SatSonar'
$archiveName = if ($EngineOnly) { 'SatSonar-engine-win-x64.zip' } else { 'SatSonar-win-x64.zip' }
$archive = Join-Path $root $archiveName

function Publish-Component([string]$Project, [string]$Output) {
    $publish = @('publish',$Project,'-c','Release','-r','win-x64',
        '--self-contained','true','-o',$Output,'-m:1','-p:RestoreLockedMode=true',"-p:ArtifactsPath=$work",
        '-p:DebugType=None','-p:DebugSymbols=false','-p:CopyOutputSymbolsToPublishDirectory=false',"-p:PathMap=$PSScriptRoot=/_/")
    & dotnet @publish
    if ($LASTEXITCODE) { throw "$Project 빌드 실패 ($LASTEXITCODE)" }
}

function Copy-Notices {
    $notices = Join-Path $stage 'notices'
    $project = if ($EngineOnly) { 'Studio.Host' } else { 'SatSonar' }
    $assets = Get-Content -LiteralPath "$work\obj\$project\project.assets.json" -Raw | ConvertFrom-Json -AsHashtable -Depth 100
    $runtime = (Get-Content -LiteralPath "$engine\SatSonar.Engine.runtimeconfig.json" -Raw | ConvertFrom-Json).runtimeOptions.includedFrameworks |
        Where-Object name -eq 'Microsoft.NETCore.App'
    $packages = @{
        DotNet = @("microsoft.netcore.app.runtime.win-x64/$($runtime.version)", 'LICENSE.TXT', 'THIRD-PARTY-NOTICES.TXT')
    }
    if (!$EngineOnly) {
        $webview = $assets.libraries.Keys | Where-Object { $_ -like 'Microsoft.Web.WebView2/*' }
        $packages.WindowsDesktop = @("microsoft.windowsdesktop.app.runtime.win-x64/$($runtime.version)", 'LICENSE')
        $packages.WebView2 = @($webview, 'LICENSE.txt', 'NOTICE.txt')
    }
    foreach ($name in $packages.Keys) {
        $package, $files = $packages[$name]
        $dir = $assets.packageFolders.Keys | ForEach-Object { Join-Path $_ $package } |
            Where-Object { Test-Path -LiteralPath $_ -PathType Container } | Select-Object -First 1
        if (!$dir) { throw "구성 요소 고지를 찾을 수 없습니다. $name" }
        foreach ($file in $files) {
            [IO.File]::Copy((Join-Path $dir $file), (Join-Path $notices "$name-$file"))
        }
    }

    if ($EngineOnly) { return }
    $ui = Join-Path $PSScriptRoot 'desktop/ui'
    $lock = Get-Content -LiteralPath "$ui/package-lock.json" -Raw | ConvertFrom-Json -AsHashtable -Depth 100
    $target = [IO.Directory]::CreateDirectory((Join-Path $notices 'ui')).FullName
    foreach ($entry in $lock.packages.GetEnumerator()) {
        if (!$entry.Key -or $entry.Value['dev']) { continue }
        $path = Join-Path $ui $entry.Key
        if ($entry.Key -eq 'node_modules/pretendard') { $path = Join-Path $path 'dist' }
        $license = Get-ChildItem -LiteralPath $path -File | Where-Object Name -Match '^LICENSE(\.txt|\.md)?$'
        if (!$license) { throw "화면 구성 요소 고지가 없습니다. $($entry.Key)" }
        $id = $entry.Key.Substring('node_modules/'.Length).Replace('/', '-')
        [IO.File]::Copy($license.FullName, (Join-Path $target "$id-$($entry.Value.version).txt"))
    }
}

Push-Location -LiteralPath $PSScriptRoot
try {
    if (!$EngineOnly) {
        Push-Location -LiteralPath 'desktop/ui'
        try {
            & npm.cmd ci --include=dev --ignore-scripts --no-fund --no-audit
            if ($LASTEXITCODE) { throw "화면 의존성 설치 실패 ($LASTEXITCODE)" }
            & npm.cmd run build
            if ($LASTEXITCODE) { throw "화면 또는 계약 검사 실패 ($LASTEXITCODE)" }
        } finally { Pop-Location }
        $desktop = Join-Path $work 'app'
        Publish-Component 'desktop/host/SatSonar.csproj' $desktop
        [IO.File]::Copy("$desktop\SatSonar.exe", "$stage\SatSonar.exe")
    }
    Publish-Component 'src/Studio.Host/Studio.Host.csproj' $engine

    # Only explicitly selected guides, notices and anonymous samples can leave the source folder.
    foreach ($relative in @(
        'README.md','docs/WORKFLOWS.md','docs/ENGINEERING.md','docs/REAL_DATA.md',
        'docs/Guide.ko.md','docs/Guide.en.md','docs/Guide.ja.md','docs/REGION_EVIDENCE.md','docs/OPERATIONS.md','docs/LOCAL_CATALOG.md',
        'contracts/studio-v1.schema.json','examples/README.md','examples/field.csv',
        'examples/network/timeseries.h5','examples/network/maskTempCoh.h5','examples/network/temporalCoherence.h5',
        'examples/network/numInvIfgram.h5','examples/network/inputs/ifgramStack.h5',
        'notices/README.md','notices/MintPy-LICENSE.txt','notices/ExcelDataReader.md',
        'notices/gdal.netcore.md','notices/NetTopologySuite.md','notices/PureHDF.md','notices/SQLitePCLRaw.txt'
    )) {
        $item = Get-Item -LiteralPath $relative -Force
        if ($item.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) { throw "연결된 파일 제외 필요 $relative" }
        $target = Join-Path $stage $relative
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
        [IO.File]::Copy($item.FullName, $target)
    }
    Copy-Notices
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
    $exe = Join-Path $install 'engine/SatSonar.Engine.exe'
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
