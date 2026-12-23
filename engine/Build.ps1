# Builds Viola's programs into dist\, and with -Setup also dist\ViolaSetup.exe, the one file a user downloads.
#   .\Build.ps1                         engine (Rust), window, text reader
#   .\Build.ps1 -InterfaceOnly          without compiling the engine again
#   .\Build.ps1 -Setup -Python <python.exe with agent\requirements-app.txt installed> [-Forbid name,name]
param([switch]$InterfaceOnly,[switch]$Offline,[switch]$Setup,[string]$Python="python",[string[]]$Forbid=@(),[string]$Destination="$PSScriptRoot\dist")
$ErrorActionPreference="Stop"
Push-Location $PSScriptRoot
try {
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    $Destination=(Resolve-Path $Destination).Path
    if (!$InterfaceOnly) {
        $options=@("build","--locked","--release")
        if ($Offline) { $options+="--offline" }
        & cargo @options
        if ($LASTEXITCODE) {throw "Rust build failed"}
        $target=if($env:CARGO_TARGET_DIR){$env:CARGO_TARGET_DIR}else{"$PSScriptRoot\target"}
        Copy-Item "$target\release\viola.exe" $Destination -Force
    }
    $fx="$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319"
    $refs=@("System","System.Core","System.Drawing","System.Windows.Forms","System.Xaml","System.Web.Extensions","System.Net.Http","System.IO.Compression","System.IO.Compression.FileSystem") | ForEach-Object {"/r:$fx\$_.dll"}
    $refs+=@("WindowsBase","PresentationCore","PresentationFramework","System.Speech") | ForEach-Object {"/r:$fx\WPF\$_.dll"}
    $look=@(
        "/resource:desktop\Look.xaml,Look.xaml",
        "/resource:assets\viola_mark_64.png,viola_mark_64.png",
        "/resource:assets\viola_mark_256.png,viola_mark_256.png",
        "/resource:assets\glide_on_dark_64.png,glide_64.png"
    )
    $window=$look+@(
        "/resource:desktop\Shell.xaml,Shell.xaml",
        "/resource:assets\viola_tray_idle.ico,viola_tray_idle.ico",
        "/resource:assets\icons\globe_24.png,icon_globe_24.png",
        "/resource:assets\icons\folder_24.png,icon_folder_24.png",
        "/resource:assets\icons\sparkles_24.png,icon_sparkles_24.png"
    )
    $common=@("/nologo","/codepage:65001","/target:winexe","/platform:x64","/optimize+","/win32icon:assets\viola.ico","/win32manifest:desktop\app.manifest")
    $sources=Get-ChildItem desktop\*.cs | Where-Object Name -ne "Setup.cs" | ForEach-Object {"desktop\$($_.Name)"}
    & "$fx\csc.exe" @common "/out:$Destination\ViolaDesktop.exe" @window @refs @sources
    if ($LASTEXITCODE) {throw "Desktop build failed"}
    if(!(Test-Path "$Destination\ReadImage.exe") -or (Get-Item tools\ReadImage.cs).LastWriteTime -gt (Get-Item "$Destination\ReadImage.exe").LastWriteTime){
        $kits=Join-Path $([Environment]::GetFolderPath("ProgramFilesX86")) "Windows Kits\10\UnionMetadata"
        $winmd=Get-ChildItem -Path "$kits\10.*\Windows.winmd" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
        if($winmd){
            $ocr=@("System.Runtime","System.Runtime.WindowsRuntime","System.Runtime.InteropServices.WindowsRuntime","System.Threading.Tasks","System.Collections") | ForEach-Object {"/r:$fx\$_.dll"}
            & "$fx\csc.exe" /nologo /target:exe /platform:x64 /optimize+ "/r:$($winmd.FullName)" @ocr "/out:$Destination\ReadImage.exe" tools\ReadImage.cs
            if($LASTEXITCODE){throw "Text reader build failed"}
        }else{Write-Warning "Windows SDK missing: no ReadImage.exe, so Viola can't read text that programs draw themselves."}
    }
    if($Setup){
        $own=@("desktop\Setup.cs","desktop\Look.cs","desktop\Square.cs")
        & "$fx\csc.exe" @common "/out:$Destination\Uninstall.exe" @look @refs @own
        if ($LASTEXITCODE) {throw "Uninstall build failed"}
        $names=@(); foreach($n in $Forbid){$names+=@("--forbid",$n)}
        & $Python tools\stage.py $Destination "$Destination\app.zip" @names
        if ($LASTEXITCODE) {throw "Collecting the app failed"}
        & "$fx\csc.exe" @common "/out:$Destination\ViolaSetup.exe" "/resource:$Destination\app.zip,app.zip" @look @refs @own
        if ($LASTEXITCODE) {throw "Setup build failed"}
        Get-Item "$Destination\ViolaSetup.exe" | ForEach-Object {"{0}  {1:n0} MB" -f $_.Name,($_.Length/1MB)}
    }
} finally { Pop-Location }
