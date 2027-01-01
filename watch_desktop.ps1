$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$python = Join-Path $root ".venv-desktop\Scripts\python.exe"
$pythonArgs = @("start_desktop.py")
if (-not (Test-Path -LiteralPath $python)) {
    $python = "py"
    $pythonArgs = @("-3.13", "start_desktop.py")
}

function Get-SourceSnapshot {
    $files = Get-ChildItem -LiteralPath $root -Filter "*.py" -File -Recurse |
        Where-Object {
            $_.FullName -notmatch '[\\/](\.git|\.venv[^\\/]*|build|dist|__pycache__)[\\/]'
        } |
        Sort-Object -Property FullName

    return (($files | ForEach-Object {
        "{0}|{1}|{2}" -f $_.FullName, $_.Length, $_.LastWriteTimeUtc.Ticks
    }) -join "`n")
}

Write-Host "Watching Python source files. Save a .py file to restart PlayEdit."
Write-Host "Press Ctrl+C to stop the watcher."

$snapshot = Get-SourceSnapshot
$app = $null
try {
    while ($true) {
        $app = Start-Process -FilePath $python -ArgumentList $pythonArgs `
            -WorkingDirectory $root -NoNewWindow -PassThru
        Write-Host "PlayEdit started (PID $($app.Id))."

        $changed = $false
        while (-not $app.HasExited) {
            Start-Sleep -Milliseconds 600
            $nextSnapshot = Get-SourceSnapshot
            if ($nextSnapshot -cne $snapshot) {
                $snapshot = $nextSnapshot
                $changed = $true
                Write-Host "Python source changed. Restarting PlayEdit..."
                break
            }
        }

        if (-not $changed) {
            Write-Host "PlayEdit closed. Watcher stopped."
            break
        }

        if (-not $app.HasExited) {
            if ($app.CloseMainWindow()) {
                if (-not $app.WaitForExit(2000)) {
                    Stop-Process -Id $app.Id -Force
                    $app.WaitForExit()
                }
            } else {
                Stop-Process -Id $app.Id -Force
                $app.WaitForExit()
            }
        }
    }
} finally {
    if ($app -and -not $app.HasExited) {
        Stop-Process -Id $app.Id -Force -ErrorAction SilentlyContinue
    }
}
