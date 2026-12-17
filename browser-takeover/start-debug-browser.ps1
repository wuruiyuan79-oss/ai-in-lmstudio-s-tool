param(
    [ValidateSet("Chrome", "Edge")]
    [string]$Browser = "Chrome",

    [ValidateRange(0, 65535)]
    [int]$Port = 0,

    [string]$ProfileDir = "",

    [switch]$Headless
)

$ErrorActionPreference = "Stop"

if ($Port -eq 0) {
    if ($Browser -eq "Edge") {
        $Port = 9223
    } else {
        $Port = 9222
    }
}
$browserKey = $Browser.ToLower()

if (-not $ProfileDir) {
    $ProfileDir = Join-Path $env:LOCALAPPDATA "LMStudioMCP\debug-browser-profiles\$Browser"
}
$ProfileDir = [System.IO.Path]::GetFullPath($ProfileDir)
New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null

$endpoint = "http://127.0.0.1:$Port"
$version = $null
try {
    $version = Invoke-RestMethod -Uri "$endpoint/json/version" -TimeoutSec 2 -UseBasicParsing
} catch {
    $version = $null
}
if ($version) {
    Write-Host "A debug browser is already listening at $endpoint ($($version.Browser))."
    Write-Host "Use browser_takeover_attach(browser=`"$browserKey`") in LM Studio, or choose another -Port/-ProfileDir."
    exit 0
}

if ($Browser -eq "Chrome") {
    $candidates = @(
        (Join-Path $env:ProgramFiles "Google\Chrome\Application\chrome.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Google\Chrome\Application\chrome.exe"),
        (Join-Path $env:LOCALAPPDATA "Google\Chrome\Application\chrome.exe")
    )
} else {
    $candidates = @(
        (Join-Path ${env:ProgramFiles(x86)} "Microsoft\Edge\Application\msedge.exe"),
        (Join-Path $env:ProgramFiles "Microsoft\Edge\Application\msedge.exe"),
        (Join-Path $env:LOCALAPPDATA "Microsoft\Edge\Application\msedge.exe")
    )
}

$exe = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
if (-not $exe) {
    throw "Could not find $Browser. Install it or choose the other -Browser value."
}

$browserArgs = @(
    "--remote-debugging-port=$Port",
    "--user-data-dir=`"$ProfileDir`"",
    "--no-first-run",
    "--no-default-browser-check"
)
if ($Headless) {
    $browserArgs += "--headless=new"
}

Write-Host "Starting $Browser with remote debugging..."
Write-Host "Profile: $ProfileDir"
Start-Process -FilePath $exe -ArgumentList $browserArgs | Out-Null

for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $version = Invoke-RestMethod -Uri "$endpoint/json/version" -TimeoutSec 2 -UseBasicParsing
        break
    } catch {
        $version = $null
    }
}

if (-not $version) {
    throw "The CDP endpoint did not start at $endpoint. If a browser is already open with this profile, close it and retry, or use a different -ProfileDir and -Port."
}

Write-Host ""
Write-Host "Debug browser ready: $($version.Browser)"
Write-Host "CDP URL: $endpoint"
Write-Host "Open the tabs you want the model to control, then call browser_takeover_attach(browser=`"$browserKey`") in LM Studio."
Write-Host "This profile is separate from your normal browser profile; sign in once if needed."
