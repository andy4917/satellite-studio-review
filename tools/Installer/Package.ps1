#Requires -Version 7.2
using namespace System.IO
using namespace System.IO.Compression
using namespace System.Security.Cryptography
using namespace System.Text
using namespace System.Xml.Linq

[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Archive,
    [string]$WebView2Installer,
    [string]$Destination,
    [string]$Version
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or ![Environment]::Is64BitProcess) { throw 'INSTALLER_WINDOWS_X64' }

$repo = [Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$archiveItem = Get-Item -LiteralPath $Archive
$checksum = (Get-Content -LiteralPath ($archiveItem.FullName + '.sha256') -Raw).Trim() -split '\s+', 2
$sourceHash = (Get-FileHash -LiteralPath $archiveItem.FullName).Hash
if ($checksum.Count -ne 2 -or $checksum[1] -cne $archiveItem.Name -or $checksum[0] -ine $sourceHash) { throw 'INSTALLER_ZIP_HASH' }
$wix = (Get-Command wix.exe -CommandType Application).Source
$toolVersion = & $wix --version
if ($LASTEXITCODE -or $toolVersion -notmatch '^7\.\d+\.\d+') { throw 'INSTALLER_WIX_VERSION' }
if (!$Destination) { $Destination = Join-Path $repo ('artifacts/launcher-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')) }
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
if (Test-Path -LiteralPath $out) { throw 'INSTALLER_OUTPUT_EXISTS' }
$installer = if ($WebView2Installer) { (Get-Item -LiteralPath $WebView2Installer).FullName }

function Invoke-WixTool([string[]]$Arguments) {
    & $wix @Arguments
    if ($LASTEXITCODE) { throw "INSTALLER_WIX_$($Arguments[0]) ($LASTEXITCODE)" }
}

function Get-FileId([string]$Relative) {
    $content = [Encoding]::UTF8.GetBytes($Relative.ToUpperInvariant())
    [Convert]::ToHexString([SHA256]::HashData($content)).Substring(0, 32)
}

function Add-Element([XElement]$Parent, [string]$Name, [hashtable]$Attributes) {
    $element = [XElement]::new($Parent.Name.Namespace + $Name)
    foreach ($key in $Attributes.Keys) { $element.SetAttributeValue($key, [string]$Attributes[$key]) }
    $Parent.Add($element)
    $element
}

function Add-Folder([DirectoryInfo]$Folder, [XElement]$Parent, [XElement]$Group, [string]$Payload) {
    $relative = [Path]::GetRelativePath($Payload, $Folder.FullName)
    $key = Get-FileId ("SatSonar/installed/" + $relative)
    $node = $Parent
    if ($relative -ne '.') {
        $node = Add-Element $Parent 'Directory' @{ Id = "D$key"; Name = $Folder.Name }
    }
    $component = Add-Element $Group 'Component' @{ Id = "C$key"; Guid = [guid]::ParseExact($key, 'N'); Directory = $node.Attribute('Id').Value }
    $null = Add-Element $component 'RegistryValue' @{
        Root = 'HKCU'; Key = 'Software\SatSonar\Installer'; Name = "C$key"
        Type = 'string'; Value = '[ProductVersion]'; KeyPath = 'yes'
    }
    $null = Add-Element $component 'RemoveFolder' @{ Id = "R$key"; On = 'uninstall' }
    foreach ($file in $Folder.GetFiles() | Sort-Object Name) {
        $rel = [Path]::GetRelativePath($Payload, $file.FullName)
        $id = if ($rel -ceq 'SatSonar.exe') { 'DesktopApp' } else { 'F' + (Get-FileId $rel) }
        $null = Add-Element $component 'File' @{ Id = $id; Source = $file.FullName }
    }
    foreach ($dir in $Folder.GetDirectories() | Sort-Object Name) {
        Add-Folder $dir $node $Group $Payload
    }
}

function Write-Payload([string]$Payload, [string]$Path) {
    $xml = [XDocument]::Parse('<Wix xmlns="http://wixtoolset.org/schemas/v4/wxs"><Fragment /></Wix>')
    $fragment = $xml.Root.FirstNode
    $tree = Add-Element $fragment 'DirectoryRef' @{ Id = 'INSTALLFOLDER' }
    $group = Add-Element $fragment 'ComponentGroup' @{ Id = 'Payload' }
    Add-Folder ([DirectoryInfo]::new($Payload)) $tree $group $Payload
    $xml.Save($Path)
}

function Export-InstallerIcon([string]$Icon, [string]$Path) {
    $bytes = [File]::ReadAllBytes($Icon)
    for ($i = 0; $i -lt [BitConverter]::ToUInt16($bytes, 4); $i++) {
        $entry = 6 + $i * 16
        $size = [BitConverter]::ToUInt32($bytes, $entry + 8)
        $offset = [BitConverter]::ToUInt32($bytes, $entry + 12)
        if ($bytes[$entry] -eq 64 -and [BitConverter]::ToUInt32($bytes, $offset) -eq 0x474E5089) {
            [File]::WriteAllBytes($Path, $bytes[$offset..($offset + $size - 1)])
            return
        }
    }
    throw 'INSTALLER_ICON'
}

function Test-WebViewInstaller([string]$Path) {
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($Path)
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.GetNameInfo([System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false) -cne 'Microsoft Corporation' -or
        $info.OriginalFilename -ine 'MicrosoftEdgeUpdateSetup.exe') { throw 'INSTALLER_RUNTIME_PUBLISHER' }
}

function Test-Payload([string]$Msi, [string]$Payload, [string]$Stage) {
    $model = Join-Path $Stage 'Verify.wxs'
    $expanded = Join-Path $Stage 'files'
    Invoke-WixTool @('msi', 'decompile', '-x', $expanded, '-o', $model, $Msi)
    [xml]$data = Get-Content -LiteralPath $model -Raw
    $package = $data.Wix.Package
    $shortcut = $data.SelectSingleNode("//*[local-name()='Shortcut' and @Target='[#DesktopApp]']")
    if ($package.Scope -ne 'perUser' -or !$shortcut -or $shortcut.Directory -ne 'ProgramMenuFolder') {
        throw 'INSTALLER_ENTRY_POINT'
    }
    $paths = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($file in $data.SelectNodes("//*[local-name()='File']")) {
        $directory = $file.ParentNode.ParentNode
        $key = $file.GetAttribute('Name')
        while ($directory.GetAttribute('Id') -ne 'INSTALLFOLDER') {
            if ($directory.LocalName -ne 'Directory') { throw "INSTALLER_OUTSIDE_APP $key" }
            $key = [Path]::Combine($directory.GetAttribute('Name'), $key)
            $directory = $directory.ParentNode
        }
        $installed = Join-Path $expanded ('File/' + $file.GetAttribute('Id'))
        if (!$paths.Add($key) -or (Get-FileHash -LiteralPath (Join-Path $Payload $key)).Hash -cne (Get-FileHash -LiteralPath $installed).Hash) {
            throw "INSTALLER_FILE $key"
        }
    }
    if ($paths.Count -ne @(Get-ChildItem -LiteralPath $Payload -File -Recurse -Force).Count) { throw 'INSTALLER_COUNT' }
    $paths.Count
}

function Get-EmbeddedPath([xml]$Manifest, [string]$Directory, [string]$Id, [string]$Name) {
    $payload = $Manifest.SelectSingleNode("//*[local-name()='Payload' and @Id='$Id']")
    if (!$payload -or $payload.Packaging -ne 'embedded' -or $payload.FilePath -cne $Name -or $payload.Container -notmatch '^\w+$') {
        throw "INSTALLER_EMBEDDED $Id"
    }
    Join-Path $Directory $payload.Container $Name
}

$null = New-Item -ItemType Directory -Path $out
$stage = Join-Path $out 'build'
$null = New-Item -ItemType Directory -Path $stage
$payload = Join-Path $stage 'payload'
$runtimeName = 'MicrosoftEdgeWebView2RuntimeInstallerX64.exe'
$runtimeFile = Join-Path $stage $runtimeName
$icon = Join-Path $repo 'desktop/host/satsonar.ico'
$logo = Join-Path $stage 'SatSonar.png'
$locale = Join-Path $PSScriptRoot 'ko-KR.wxl'
$msi = Join-Path $stage 'SatSonar.msi'
$extensions = 'WixToolset.BootstrapperApplications.wixext/7.0.0', 'WixToolset.Util.wixext/7.0.0'

Push-Location -LiteralPath $stage
try {
    [ZipFile]::ExtractToDirectory($archiveItem.FullName, $payload)
    foreach ($file in 'SatSonar.exe', 'engine/SatSonar.Engine.exe', 'engine/SatSonar.Engine.dll',
        'contracts/studio-v1.schema.json', 'notices/WebView2-LICENSE.txt', 'notices/WebView2-NOTICE.txt') {
        if (![File]::Exists((Join-Path $payload $file))) { throw "INSTALLER_PAYLOAD_MISSING $file" }
    }
    $appVersion = [Diagnostics.FileVersionInfo]::GetVersionInfo("$payload/SatSonar.exe").ProductVersion
    if ($appVersion -cne [Diagnostics.FileVersionInfo]::GetVersionInfo("$payload/engine/SatSonar.Engine.dll").ProductVersion) {
        throw 'INSTALLER_VERSION_MISMATCH'
    }
    if (!$Version) { $Version = $appVersion.Split('+')[0] }
    if ($Version -notmatch '^\d{1,3}\.\d{1,3}\.\d{1,5}$' -or ([version]$Version).Major -gt 255 -or
        ([version]$Version).Minor -gt 255 -or ([version]$Version).Build -gt 65535) { throw 'INSTALLER_VERSION' }
    if ($installer) {
        if ([Path]::GetFileName($installer) -ine $runtimeName) { throw 'INSTALLER_RUNTIME_NAME' }
        [File]::Copy($installer, $runtimeFile)
    } else {
        Invoke-WebRequest -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124701' -OutFile $runtimeFile
    }
    Test-WebViewInstaller $runtimeFile
    $runtimeHash = (Get-FileHash -LiteralPath $runtimeFile).Hash

    foreach ($extension in $extensions) { Invoke-WixTool @('extension', 'add', $extension) }
    Write-Payload $payload "$stage/Payload.wxs"
    Export-InstallerIcon $icon $logo
    $shared = @('-arch', 'x64', '-wx', '-d', "Version=$Version", '-d', "Icon=$icon")
    Invoke-WixTool (@('build', "$PSScriptRoot/Application.wxs", "$stage/Payload.wxs", '-o', $msi) + $shared)
    $name = "SatSonar-Launcher-$Version-x64.exe"
    $bundle = Join-Path $stage $name
    Invoke-WixTool (@('build', "$PSScriptRoot/Launcher.wxs", '-ext', $extensions[0], '-ext', $extensions[1],
        '-dcl', 'none', '-d', "WebView=$runtimeFile", '-d', "Msi=$msi", '-d', "Logo=$logo", '-d', "Locale=$locale", '-o', $bundle) + $shared)

    $chain = Join-Path $stage 'verify'
    Invoke-WixTool @('burn', 'extract', $bundle, '-o', $chain, '-oba', "$stage/boot")
    [xml]$manifest = Get-Content -LiteralPath "$stage/boot/manifest.xml" -Raw
    if ($manifest.BurnManifest.Registration.Scope -ne 'perUser' -or
        $manifest.BurnManifest.Chain.MsiPackage.Scope -ne 'perUser' -or
        $manifest.BurnManifest.Chain.ExePackage.Permanent -ne 'yes') { throw 'INSTALLER_SCOPE' }
    $embeddedMsi = Get-EmbeddedPath $manifest $chain 'SatSonar' 'SatSonar.msi'
    $embeddedRuntime = Get-EmbeddedPath $manifest $chain 'WebView2' $runtimeName
    if ((Get-FileHash -LiteralPath $embeddedMsi).Hash -cne (Get-FileHash -LiteralPath $msi).Hash -or
        (Get-FileHash -LiteralPath $embeddedRuntime).Hash -cne $runtimeHash -or
        (Get-FileHash -LiteralPath $archiveItem.FullName).Hash -cne $sourceHash) { throw 'INSTALLER_CONTAINER' }

    $count = Test-Payload $embeddedMsi $payload $stage
    $dist = Join-Path $out 'dist'
    $null = New-Item -ItemType Directory -Path $dist
    $hash = (Get-FileHash -LiteralPath $bundle).Hash.ToLowerInvariant()
    "$hash  $name" | Set-Content -LiteralPath "$dist/$name.sha256" -Encoding ascii
    [ordered]@{
        application = $appVersion; version = $Version; source = $sourceHash
        webView2 = $runtimeHash; files = $count; launcher = $hash; toolset = $toolVersion
    } | ConvertTo-Json | Set-Content -LiteralPath "$out/receipt.json" -Encoding utf8NoBOM
    [File]::Copy("$PSScriptRoot/INSTALL.ko.txt", "$dist/설치 안내.txt")
    [File]::Move($bundle, (Join-Path $dist $name))
    Write-Output (Join-Path $dist $name)
} finally {
    Pop-Location
}
