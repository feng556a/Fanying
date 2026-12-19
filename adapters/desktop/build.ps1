param([switch]$ReuseDock)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$bin = Join-Path $root '.cache\desktop\bin'
$app = Join-Path $bin 'app'
$dock = Join-Path $root '.cache\go-dock\bin'
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (!$ReuseDock -or !(Test-Path "$dock\Fanying.Go.exe")) {
    & "$root\adapters\dsh-go\build.ps1" | Out-Null
}
New-Item -ItemType Directory -Force -Path "$app\dock" | Out-Null
Copy-Item -LiteralPath "$dock\web" -Destination "$app\dock" -Force -Recurse
foreach($file in @("Fanying.Go.exe","Microsoft.Web.WebView2.Core.dll","Microsoft.Web.WebView2.WinForms.dll","WebView2Loader.dll","LICENSE.txt","NOTICE.txt")){
    Copy-Item -LiteralPath "$dock\$file" -Destination "$app\dock" -Force
    if ($file -ne 'Fanying.Go.exe') { Copy-Item -LiteralPath "$dock\$file" -Destination $app -Force }
}
# A small record at sunset. Write an ICO containing multiple PNG resolutions.
Add-Type -AssemblyName System.Drawing
$icon = Join-Path $app 'Fanying.ico'
$writer = New-Object IO.BinaryWriter([IO.File]::Create($icon))
try {
    $sizes=16,32,48,64,128,256
    $images=@()
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]$sizes.Count)
    $offset=6+16*$sizes.Count
    foreach($size in $sizes) {
        $bitmap = New-Object Drawing.Bitmap($size,$size)
        $g = [Drawing.Graphics]::FromImage($bitmap)
        $g.SmoothingMode='AntiAlias'
        $g.ScaleTransform(($size/100.0),($size/100.0))
        $ink = New-Object Drawing.SolidBrush([Drawing.Color]::FromArgb(16,67,66))
        $mint = New-Object Drawing.SolidBrush([Drawing.Color]::FromArgb(131,223,196))
        $gold = New-Object Drawing.SolidBrush([Drawing.Color]::FromArgb(255,195,116))
        $g.FillEllipse($ink,1,1,98,98)
        $g.FillEllipse($gold,52,21,24,24)
        $g.FillPolygon([Drawing.Brushes]::White,[Drawing.Point[]]@([Drawing.Point]::new(46,15),[Drawing.Point]::new(46,60),[Drawing.Point]::new(20,60)))
        $g.FillPolygon($mint,[Drawing.Point[]]@([Drawing.Point]::new(51,36),[Drawing.Point]::new(51,60),[Drawing.Point]::new(68,60)))
        $g.FillPolygon($mint,[Drawing.Point[]]@([Drawing.Point]::new(18,65),[Drawing.Point]::new(82,65),[Drawing.Point]::new(68,77),[Drawing.Point]::new(29,77)))
        $memory = New-Object IO.MemoryStream
        $bitmap.Save($memory,[Drawing.Imaging.ImageFormat]::Png)
        $images+=,($memory.ToArray())
        $writer.Write([byte]($size%256))
        $writer.Write([byte]($size%256))
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]32)
        $writer.Write([int]$memory.Length)
        $writer.Write([int]$offset)
        $offset+=$memory.Length
        $g.Dispose(); $bitmap.Dispose(); $memory.Dispose(); $ink.Dispose(); $mint.Dispose(); $gold.Dispose()
    }
    foreach($image in $images) { $writer.Write([byte[]]$image) }
} finally { $writer.Dispose() }
$refs = @("/r:System.Drawing.dll","/r:System.Windows.Forms.dll","/r:System.Web.Extensions.dll",
    "/r:$app\Microsoft.Web.WebView2.Core.dll","/r:$app\Microsoft.Web.WebView2.WinForms.dll")
& $csc /nologo /codepage:65001 /platform:x64 /optimize+ /target:winexe /win32icon:$icon /out:"$bin\Fanying.exe" @refs "$PSScriptRoot\MusicWindow.cs"
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed' }
& $csc /nologo /codepage:65001 /platform:x64 /optimize+ /target:exe /win32icon:$icon /out:"$app\qqm.exe" "$PSScriptRoot\Cli.cs"
if ($LASTEXITCODE -ne 0) { throw 'CLI build failed' }
Write-Output "$bin\Fanying.exe"
