# Local paths are intentionally kept out of source control.
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$launcher = Join-Path $project 'VideoScribe.lnk'
$python = Join-Path $project '.lab\rc1-runtime\pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = Join-Path $project '.venv\Scripts\pythonw.exe' }
$icon = Join-Path $project 'scribe\VideoScribe.ico'
if (-not (Test-Path -LiteralPath $python)) { throw 'Please install the project environment first.' }
if (Test-Path -LiteralPath $launcher) { throw 'VideoScribe.lnk already exists.' }
Add-Type -AssemblyName System.Drawing
$bitmap = [System.Drawing.Bitmap]::new(64,64)
$canvas = [System.Drawing.Graphics]::FromImage($bitmap)
$canvas.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$color = [System.Drawing.SolidBrush]::new([System.Drawing.ColorTranslator]::FromHtml('#007267'))
$canvas.FillRectangle($color, 0,12,64,40)
$canvas.FillRectangle($color, 12,0,40,64)
foreach ($x in @(0,40)) {
    foreach ($y in @(0,40)) { $canvas.FillEllipse($color, $x, $y, 24, 24) }
}
$pen = [System.Drawing.Pen]::new([System.Drawing.Color]::White,5)
$pen.StartCap = $pen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
$lengths = @(5,12,19,10,5)
for ($i=0; $i -lt 5; $i++) {
    $x = 12 + $i*10
    $canvas.DrawLine($pen,$x,(32-$lengths[$i]),$x,(32+$lengths[$i]))
}
$symbol = [System.Drawing.Icon]::FromHandle($bitmap.GetHicon())
$output = [System.IO.File]::Open($icon, [System.IO.FileMode]::Create)
try { $symbol.Save($output) }
finally { $output.Dispose(); $symbol.Dispose(); $canvas.Dispose(); $pen.Dispose(); $color.Dispose(); $bitmap.Dispose() }
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($launcher)
$link.TargetPath = $python
$link.Arguments = '-E -s -B -X utf8 "' + (Join-Path $project 'start.pyw') + '"'
$link.WorkingDirectory = $project
$link.IconLocation = $icon + ',0'
$link.Description = 'VideoScribe'
$link.Save()
