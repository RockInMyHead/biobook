$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$document = [System.Drawing.Printing.PrintDocument]::new()
$image = [System.Drawing.Image]::FromFile($env:LAB_JOURNAL_LABEL)
try {
    $document.DocumentName = 'Lab-Journal QR'
    $document.PrinterSettings.PrinterName = $env:LAB_JOURNAL_QUEUE
    if (-not $document.PrinterSettings.IsValid) { throw 'Printer is no longer available' }
    $document.PrintController = [System.Drawing.Printing.StandardPrintController]::new()
    $width = [int][Math]::Round([int]$env:LAB_JOURNAL_WIDTH * 100 / 25.4)
    $height = [int][Math]::Round([int]$env:LAB_JOURNAL_HEIGHT * 100 / 25.4)
    $document.DefaultPageSettings.PaperSize = [System.Drawing.Printing.PaperSize]::new('Lab-Journal QR', $width, $height)
    $document.DefaultPageSettings.Margins = [System.Drawing.Printing.Margins]::new(0, 0, 0, 0)
    $document.add_PrintPage({
        param($sender, $page)
        $page.Graphics.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
        $page.Graphics.DrawImage($image, $page.MarginBounds)
        $page.HasMorePages = $false
    })
    $document.Print()
} finally {
    $image.Dispose()
    $document.Dispose()
}
