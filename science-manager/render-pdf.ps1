param(
    [Parameter(Mandatory)][string]$DocumentPath,
    [Parameter(Mandatory)][int]$PageNumber
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$fileType = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$pdfType = [Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf,ContentType=WindowsRuntime]
$streamType = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$optionsType = [Windows.Data.Pdf.PdfPageRenderOptions,Windows.Data.Pdf,ContentType=WindowsRuntime]
$encoderType = [Windows.Graphics.Imaging.BitmapEncoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]

# Windows PowerShell 5.1 consumes WinRT operations through their .NET Task adapters.
$methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1
}
$getTask = $methods | Where-Object { $_.IsGenericMethod -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$getAction = $methods | Where-Object { !$_.IsGenericMethod -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Wait-Result($Operation, $Type) {
    $task = $getTask.MakeGenericMethod($Type).Invoke($null, @($Operation))
    $task.GetAwaiter().GetResult()
}
$file = Wait-Result ($fileType::GetFileFromPathAsync($DocumentPath)) $fileType
$pdf = Wait-Result ($pdfType::LoadFromFileAsync($file)) $pdfType
if ($PageNumber -lt 1 -or $PageNumber -gt $pdf.PageCount) { throw 'Invalid PDF page number' }
$page = $pdf.GetPage($PageNumber - 1)
$stream = $streamType::new()
$bytes = [IO.MemoryStream]::new()
try {
    $options = $optionsType::new()
    $options.DestinationWidth = 1440
    $options.BitmapEncoderId = $encoderType::PngEncoderId
    $action = $getAction.Invoke($null, @($page.RenderToStreamAsync($stream, $options)))
    $action.GetAwaiter().GetResult() | Out-Null
    $stream.Seek(0)
    $reader = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
    $reader.CopyTo($bytes)
    @{ page=$PageNumber; pages=$pdf.PageCount; png=[Convert]::ToBase64String($bytes.ToArray()) } | ConvertTo-Json -Compress
} finally {
    $bytes.Dispose()
    $stream.Dispose()
    $page.Dispose()
}
