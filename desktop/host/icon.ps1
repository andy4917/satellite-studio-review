# Draws satsonar.ico from the same geometry as the in-app mark (24-unit grid).
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$sizes = 16, 20, 24, 32, 40, 48, 64, 128, 256
$images = foreach ($size in $sizes) {
    $bitmap = [Drawing.Bitmap]::new($size, $size)
    $g = [Drawing.Graphics]::FromImage($bitmap)
    $g.SmoothingMode = 'AntiAlias'
    $u = $size / 24.0
    $shape = [Drawing.Drawing2D.GraphicsPath]::new()
    $d = 5 * $u; $e = $size - 0.01
    $shape.AddArc(0, 0, $d, $d, 180, 90); $shape.AddArc($e - $d, 0, $d, $d, 270, 90)
    $shape.AddArc($e - $d, $e - $d, $d, $d, 0, 90); $shape.AddArc(0, $e - $d, $d, $d, 90, 90); $shape.CloseFigure()
    $g.FillPath([Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#13242d')), $shape)
    $pen = [Drawing.Pen]::new([Drawing.ColorTranslator]::FromHtml('#dbe3e5'), [Math]::Max(1.6, 2.4 * $u))
    $r = 6.6
    $g.DrawArc($pen, [float]((12 - $r) * $u), [float]((3.4 - $r) * $u), [float](2 * $r * $u), [float](2 * $r * $u), 0, 180)
    $g.DrawArc($pen, [float]((12 - $r) * $u), [float]((20.6 - $r) * $u), [float](2 * $r * $u), [float](2 * $r * $u), 180, 180)
    $dot = [Math]::Max(1.5, 1.9 * $u)
    $g.FillEllipse([Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#ff7fbf')), [float](12 * $u - $dot), [float](12 * $u - $dot), [float](2 * $dot), [float](2 * $dot))
    $stream = [IO.MemoryStream]::new(); $bitmap.Save($stream, [Drawing.Imaging.ImageFormat]::Png)
    , $stream.ToArray()
}
$out = [IO.MemoryStream]::new(); $w = [IO.BinaryWriter]::new($out)
$w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]$sizes.Count)
$offset = 6 + 16 * $sizes.Count
for ($i = 0; $i -lt $sizes.Count; $i++) {
    $w.Write([byte]($sizes[$i] % 256)); $w.Write([byte]($sizes[$i] % 256)); $w.Write([byte]0); $w.Write([byte]0); $w.Write([uint16]1); $w.Write([uint16]32)
    $w.Write([uint32]$images[$i].Length); $w.Write([uint32]$offset); $offset += $images[$i].Length
}
foreach ($image in $images) { $w.Write($image) }
[IO.File]::WriteAllBytes("$PSScriptRoot\satsonar.ico", $out.ToArray())
