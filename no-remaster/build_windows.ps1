$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
Set-Location $PSScriptRoot
if ($env:OS -ne "Windows_NT") { throw "Windows 上で実行してください。" }
function Invoke-Checked {
    param([string]$Command, [string[]]$Arguments)
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command failed ($LASTEXITCODE)" }
}
if (!(Test-Path ".build-venv\Scripts\python.exe")) {
    Invoke-Checked "python" @("-c", "import sys; assert sys.version_info[:2] == (3, 12), sys.version")
    Invoke-Checked "python" @("-m", "venv", ".build-venv")
}
$python = Join-Path $PSScriptRoot ".build-venv\Scripts\python.exe"
Invoke-Checked $python @("-m", "pip", "install", "-r", "requirements-build.txt")
Invoke-Checked $python @("-m", "unittest", "discover", "-s", "motion_work/tests", "-v")
Invoke-Checked $python @("-m", "PyInstaller", "--clean", "--noconfirm", "AsgardExporter.spec")
$worker = Join-Path $PSScriptRoot "dist\AsgardExporter\AsgardExporterWorker.exe"
Invoke-Checked $worker @("--self-test")
Invoke-Checked $python @("collect_notices.py", "dist\AsgardExporter\ThirdPartyNotices")
Copy-Item "README_JA.txt" "dist\AsgardExporter\README_JA.txt" -Force
Copy-Item "README.md" "dist\AsgardExporter\README.md" -Force
Copy-Item "CHANGELOG.md" "dist\AsgardExporter\CHANGELOG.md" -Force
$sourceCommit = $env:GITHUB_SHA
$sourceState = "ci"
if (!$sourceCommit) {
    $sourceCommit = "unknown"
    $sourceState = "unknown"
    if (Get-Command git -ErrorAction SilentlyContinue) {
        $head = & git rev-parse HEAD 2>$null
        if ($LASTEXITCODE -eq 0) {
            $sourceCommit = "$head".Trim()
            $changes = & git status --porcelain -- .
            $sourceState = if ($changes) { "dirty" } else { "clean" }
        }
    }
}
$buildInfo = [ordered]@{
    name = "アスガルド出力ツール"
    version = "18"
    variant = "NoRemaster"
    source_commit = $sourceCommit
    source_state = $sourceState
    built_at_utc = [DateTime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ")
}
$buildInfo | ConvertTo-Json | Set-Content -Encoding UTF8 "dist\AsgardExporter\BUILD_INFO.json"
$release = Join-Path $PSScriptRoot "release"
New-Item -ItemType Directory -Force $release | Out-Null
$zip = Join-Path $release "AsgardExporter_Windows_v18_NoRemaster.zip"
Compress-Archive -Path "dist\AsgardExporter" -DestinationPath $zip -Force
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  AsgardExporter_Windows_v18_NoRemaster.zip" | Set-Content -Encoding ascii (Join-Path $release "SHA256SUMS.txt")
Write-Host "Created $zip"
