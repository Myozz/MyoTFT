param([string]$RequestPath,[string]$FixturePath,[string]$CaptureFixturePath)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class MyoTftCaptureDpi {
 [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr value);
}
'@
# Native calibration is expressed in physical TFT client pixels, including mixed-DPI monitors.
if ([MyoTftCaptureDpi]::SetThreadDpiAwarenessContext([IntPtr](-4)) -eq [IntPtr]::Zero) { throw 'Cannot establish physical-pixel capture context' }
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 } | Select-Object -First 1
function Await($operation,$type) { $task=$asTask.MakeGenericMethod($type).Invoke($null,@($operation)); if(-not $task.Wait(5000)){throw 'OCR operation timeout'}; $task.Result }
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
if($null -eq $engine){throw 'English Windows OCR unavailable'}
function Read-Png([string]$path) {
 $file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
 $stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
 try { $decoder=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]);$bitmap=Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);try { (Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])).Text } finally {$bitmap.Dispose()} } finally {$stream.Dispose()}
}
if($FixturePath){ @{text=(Read-Png ([IO.Path]::GetFullPath($FixturePath)))} | ConvertTo-Json -Compress;exit }
if(-not $RequestPath){throw 'RequestPath required'}
$request=Get-Content -LiteralPath $RequestPath -Raw | ConvertFrom-Json
$dir=[IO.Path]::GetDirectoryName($RequestPath)
$names=@();$hashes=@();$captured=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
function Capture($roi,[string]$name) {
 $bitmap=[Drawing.Bitmap]::new([int]$roi.width,[int]$roi.height)
 try { $graphics=[Drawing.Graphics]::FromImage($bitmap);try {$graphics.CopyFromScreen([int]($request.x+$roi.x),[int]($request.y+$roi.y),0,0,$bitmap.Size)}finally{$graphics.Dispose()};$path=Join-Path $dir ($name+'.png');$bitmap.Save($path,[Drawing.Imaging.ImageFormat]::Png);$path }finally{$bitmap.Dispose()}
}
try {
 $shop=$request.calibration.shop;$goldRoi=$request.calibration.gold
 $left=[Math]::Min($shop.x,$goldRoi.x);$top=[Math]::Min($shop.y,$goldRoi.y)
 $right=[Math]::Max(($shop.x+$shop.width),($goldRoi.x+$goldRoi.width));$bottom=[Math]::Max(($shop.y+$shop.height),($goldRoi.y+$goldRoi.height))
 $capture=if($CaptureFixturePath){[IO.Path]::GetFullPath($CaptureFixturePath)}else{Capture @{x=$left;y=$top;width=($right-$left);height=($bottom-$top)} 'capture'}
 $source=[Drawing.Bitmap]::new($capture)
 if($source.Width -ne ($right-$left) -or $source.Height -ne ($bottom-$top)){$source.Dispose();throw 'Capture dimensions mismatch'}
 try {
  for($i=0;$i -lt 5;$i++) { $a=[int][Math]::Floor($shop.width*$i/5);$b=[int][Math]::Floor($shop.width*($i+1)/5);$crop=$source.Clone([Drawing.Rectangle]::new([int]($shop.x-$left+$a),[int]($shop.y-$top),[int]($b-$a),[int]$shop.height),$source.PixelFormat);try{$crop.Save((Join-Path $dir ('slot'+$i+'.png')),[Drawing.Imaging.ImageFormat]::Png)}finally{$crop.Dispose()} }
  $crop=$source.Clone([Drawing.Rectangle]::new([int]($goldRoi.x-$left),[int]($goldRoi.y-$top),[int]$goldRoi.width,[int]$goldRoi.height),$source.PixelFormat);$goldPath=Join-Path $dir 'gold.png';try{$crop.Save($goldPath,[Drawing.Imaging.ImageFormat]::Png)}finally{$crop.Dispose()}
 }finally{$source.Dispose()}
 if(-not $CaptureFixturePath){Remove-Item -LiteralPath $capture -Force}
 for($i=0;$i -lt 5;$i++) { $png=Join-Path $dir ('slot'+$i+'.png');$names+=((Read-Png $png).Trim());$hashes+=(Get-FileHash -LiteralPath $png -Algorithm SHA256).Hash;Remove-Item -LiteralPath $png -Force }
 $goldText=(Read-Png $goldPath).Trim();if($goldText -notmatch '^\d{1,3}$'){throw 'Ambiguous gold OCR'};$gold=[int]$goldText;if($gold -gt 100){throw 'Gold out of range'}
 @{captured_ms=$captured;gold=$gold;names=$names;hashes=$hashes} | ConvertTo-Json -Compress
} finally {foreach($name in @('capture','gold','slot0','slot1','slot2','slot3','slot4')){$owned=Join-Path $dir ($name+'.png');if((Test-Path -LiteralPath $owned) -and ((-not $CaptureFixturePath) -or ([IO.Path]::GetFullPath($owned) -ne [IO.Path]::GetFullPath($CaptureFixturePath)))){Remove-Item -LiteralPath $owned -Force}}}
