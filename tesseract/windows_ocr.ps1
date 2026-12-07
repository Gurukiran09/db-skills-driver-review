param(
    [Parameter(Mandatory = $true)][string]$Images,
    [Parameter(Mandatory = $true)][string]$Output
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { throw 'Enable a Windows OCR language, such as English.' }

$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
    $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Wait-Operation($Operation, [Type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    return $task.GetAwaiter().GetResult()
}

function Read-Image([string]$Path) {
    $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
    try {
        $writer = [Windows.Storage.Streams.DataWriter]::new($stream)
        try {
            $writer.WriteBytes([IO.File]::ReadAllBytes($Path))
            $null = Wait-Operation ($writer.StoreAsync()) ([uint32])
            $null = $writer.DetachStream()
        } finally { $writer.Dispose() }
        $stream.Seek(0)
        $decoder = Wait-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Wait-Operation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        try {
            $result = Wait-Operation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            return @($result.Lines | ForEach-Object { $_.Text })
        } finally { $bitmap.Dispose() }
    } finally { $stream.Dispose() }
}

$records = @{}
Get-ChildItem -LiteralPath $Images -Directory | Where-Object Name -match '^driver-\d+$' | ForEach-Object {
    $driver = $_
    $pages = @{}
    foreach ($name in @('form', 'supporting-documents')) {
        $file = Join-Path $driver.FullName ($name + '.png')
        if (Test-Path -LiteralPath $file) { $pages[$name] = @(Read-Image $file) }
    }
    $fields = Join-Path $driver.FullName 'form-fields'
    if (Test-Path -LiteralPath $fields) {
        Get-ChildItem -LiteralPath $fields -Filter '*.png' -File | ForEach-Object {
            $pages[$_.BaseName] = @(Read-Image $_.FullName)
        }
    }
    $records[$driver.Name] = $pages
}
[IO.File]::WriteAllText([IO.Path]::GetFullPath($Output), ($records | ConvertTo-Json -Depth 6))
