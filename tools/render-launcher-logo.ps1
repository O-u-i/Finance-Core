param(
    [string]$SourcePath = (Join-Path $PSScriptRoot '../public/branding/logo.svg'),
    [string]$OutputPath = (Join-Path $PSScriptRoot '../public/branding/launcher-logo.png'),
    [string]$IconOutputPath = (Join-Path $PSScriptRoot '../public/branding/launcher-icon.ico')
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase

function Get-Translation([string]$value) {
    if ([string]::IsNullOrWhiteSpace($value)) { return @(0.0, 0.0) }
    if ($value -notmatch '^\s*translate\(\s*([-+0-9.eE]+)(?:[ ,]+([-+0-9.eE]+))?\s*\)\s*$') {
        throw 'The FC logo contains an unsupported transform.'
    }
    $x = [double]::Parse($Matches[1], [Globalization.CultureInfo]::InvariantCulture)
    $y = if ($Matches.ContainsKey(2)) { [double]::Parse($Matches[2], [Globalization.CultureInfo]::InvariantCulture) } else { 0.0 }
    return @($x, $y)
}

$xml = [System.Xml.XmlDocument]::new()
$xml.XmlResolver = $null
$xml.Load((Resolve-Path -LiteralPath $SourcePath).Path)
$svg = $xml.DocumentElement
if ($svg.LocalName -ne 'svg' -or $svg.GetAttribute('viewBox') -ne '0 0 946 220') {
    throw 'The FC logo viewBox changed; review the renderer before regenerating.'
}
$group = $svg.SelectSingleNode("./*[local-name()='g']")
if ($null -eq $group -or $group.GetAttribute('fill') -ne '#000000') {
    throw 'The FC logo group changed; review the renderer before regenerating.'
}
$paths = $group.SelectNodes("./*[local-name()='path']")
if ($paths.Count -ne 5 -or $group.SelectNodes('./*').Count -ne $paths.Count) {
    throw 'The FC logo shapes changed; review the renderer before regenerating.'
}

$visual = [System.Windows.Media.DrawingVisual]::new()
$drawing = $visual.RenderOpen()
try {
    $drawing.PushTransform([System.Windows.Media.ScaleTransform]::new(378.0 / 946.0, 88.0 / 220.0))
    $translation = Get-Translation ($group.GetAttribute('transform'))
    $drawing.PushTransform([System.Windows.Media.TranslateTransform]::new($translation[0], $translation[1]))
    foreach ($path in $paths) {
        $translation = Get-Translation ($path.GetAttribute('transform'))
        $drawing.PushTransform([System.Windows.Media.TranslateTransform]::new($translation[0], $translation[1]))
        $geometry = [System.Windows.Media.Geometry]::Parse($path.GetAttribute('d')).Clone()
        if ($path.GetAttribute('fill-rule') -eq 'evenodd') {
            $geometry.FillRule = [System.Windows.Media.FillRule]::EvenOdd
        }
        $drawing.DrawGeometry([System.Windows.Media.Brushes]::Black, $null, $geometry)
        $drawing.Pop()
    }
    $drawing.Pop()
    $drawing.Pop()
}
finally { $drawing.Close() }

$bitmap = [System.Windows.Media.Imaging.RenderTargetBitmap]::new(378, 88, 96, 96, [System.Windows.Media.PixelFormats]::Pbgra32)
$bitmap.Render($visual)
$encoder = [System.Windows.Media.Imaging.PngBitmapEncoder]::new()
$encoder.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
$stream = [System.IO.File]::Open($OutputPath, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
try { $encoder.Save($stream) }
finally { $stream.Dispose() }

$iconVisual = [System.Windows.Media.DrawingVisual]::new()
$iconDrawing = $iconVisual.RenderOpen()
try {
    $paper = [System.Windows.Media.SolidColorBrush]::new([System.Windows.Media.Color]::FromRgb(247, 248, 245))
    $iconDrawing.DrawRoundedRectangle($paper, $null, [System.Windows.Rect]::new(0, 0, 64, 64), 6, 6)
    $iconDrawing.DrawImage($bitmap, [System.Windows.Rect]::new(4, 25.5, 56, 13))
}
finally { $iconDrawing.Close() }
$iconBitmap = [System.Windows.Media.Imaging.RenderTargetBitmap]::new(64, 64, 96, 96, [System.Windows.Media.PixelFormats]::Pbgra32)
$iconBitmap.Render($iconVisual)
$iconEncoder = [System.Windows.Media.Imaging.PngBitmapEncoder]::new()
$iconEncoder.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($iconBitmap))
$imageStream = [System.IO.MemoryStream]::new()
try {
    $iconEncoder.Save($imageStream)
    $png = $imageStream.ToArray()
    $iconStream = [System.IO.File]::Open($IconOutputPath, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $writer = [System.IO.BinaryWriter]::new($iconStream)
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]1)
        $writer.Write([byte]64)
        $writer.Write([byte]64)
        $writer.Write([byte]0)
        $writer.Write([byte]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]32)
        $writer.Write([uint32]$png.Length)
        $writer.Write([uint32]22)
        $writer.Write($png)
        $writer.Flush()
    }
    finally { $iconStream.Dispose() }
}
finally { $imageStream.Dispose() }
