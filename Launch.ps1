param([switch]$SelfTest)
$ErrorActionPreference = 'Stop'
$macroData = Join-Path $env:LOCALAPPDATA 'GameLineMacro'
New-Item -ItemType Directory -Force -Path $macroData | Out-Null
$macroLog = Join-Path $macroData 'launcher.log'
try {
    Add-Type -AssemblyName System.Windows.Forms
    $macroExe = Join-Path $PSScriptRoot 'KeyboardMouseRecorder.exe'
    if (-not (Test-Path -LiteralPath $macroExe)) { throw 'KeyboardMouseRecorder.exe is missing. Extract the complete ZIP first.' }
    Add-Content -LiteralPath $macroLog -Value "$(Get-Date -Format o) Starting selftest=$SelfTest exe=$macroExe"
    $macroArgs = @{ FilePath=$macroExe; WorkingDirectory=$PSScriptRoot; PassThru=$true; Wait=$true; WindowStyle='Hidden'; RedirectStandardError=(Join-Path $macroData 'bootloader-stderr.log'); RedirectStandardOutput=(Join-Path $macroData 'bootloader-stdout.log') }
    if ($SelfTest) {
        $macroArgs.ArgumentList = '--self-test'
        $macroReport = Join-Path $macroData 'self-test.json'
        if (Test-Path -LiteralPath $macroReport) { Remove-Item -LiteralPath $macroReport }
    }
    $macroProcess = Start-Process @macroArgs
    Add-Content -LiteralPath $macroLog -Value "$(Get-Date -Format o) ExitCode=$($macroProcess.ExitCode)"
    if ($macroProcess.ExitCode -ne 0) { throw "Application exit code $($macroProcess.ExitCode). Logs: $macroData" }
    if ($SelfTest) {
        if (-not (Test-Path -LiteralPath $macroReport)) { throw 'No self-test report. Another instance may be running. Close it and retry.' }
        $macroResult = Get-Content -LiteralPath $macroReport -Raw | ConvertFrom-Json
        if (-not $macroResult.hooks_ready) { throw 'Input hook initialization failed.' }
        [System.Windows.Forms.MessageBox]::Show("Self-test passed (GUI/runtime/input hooks). Game compatibility is not tested.`nLogs: $macroData",'KeyboardMouseRecorder v1.2') | Out-Null
    }
} catch {
    $macroError = $_.Exception.ToString()
    Add-Content -LiteralPath $macroLog -Value "$(Get-Date -Format o) ERROR $macroError"
    try { [System.Windows.Forms.MessageBox]::Show("Launch failed:`n$macroError`nLogs: $macroData",'KeyboardMouseRecorder v1.2') | Out-Null } catch { Write-Host $macroError }
    exit 1
}
