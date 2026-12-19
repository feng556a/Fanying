$ErrorActionPreference='Stop'
$root=(Resolve-Path "$PSScriptRoot\..\..").Path
$cache=Join-Path $root '.cache\go-dock'
$out=Join-Path $cache 'bin'
$wv=Join-Path $cache 'wv2'
$zip=Join-Path $cache 'webview2.zip'
$net="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$version='1.0.4370.26'
$sha='1C0DACAC84B70109B3FD42F90C53A0BA942ABC3A87590D7A4E0CCD86E4A06CF4'
New-Item -ItemType Directory -Force -Path "$out\web" | Out-Null
if (!(Test-Path -LiteralPath $zip)) {
    Invoke-WebRequest -UseBasicParsing -Uri "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg" -OutFile $zip
}
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $sha) {throw 'WebView2 package checksum failed'}
Expand-Archive -LiteralPath $zip -DestinationPath $wv -Force
Copy-Item -LiteralPath "$wv\runtimes\win-x64\native\WebView2Loader.dll","$wv\lib\net462\Microsoft.Web.WebView2.Core.dll","$wv\lib\net462\Microsoft.Web.WebView2.WinForms.dll","$wv\LICENSE.txt","$wv\NOTICE.txt" -Destination $out
$web=Join-Path $root 'src\qqm_agent\companion\web'
Copy-Item -LiteralPath "$PSScriptRoot\index.html","$PSScriptRoot\bridge.js","$web\xiya-dock.js","$web\xiya-dock.css","$web\tide.svg" -Destination "$out\web"
$references=@("/r:$net\WPF\UIAutomationClient.dll","/r:$net\WPF\UIAutomationTypes.dll","/r:$net\WPF\WindowsBase.dll",
    "/r:System.Drawing.dll","/r:System.Windows.Forms.dll","/r:System.Web.Extensions.dll",
    "/r:$out\Microsoft.Web.WebView2.Core.dll","/r:$out\Microsoft.Web.WebView2.WinForms.dll")
& "$net\csc.exe" /nologo /codepage:65001 /target:winexe /optimize+ /platform:x64 /out:"$out\Fanying.Go.exe" @references "$PSScriptRoot\GoAnchor.cs" "$PSScriptRoot\DockWindow.cs"
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
Write-Output "$out\Fanying.Go.exe"
