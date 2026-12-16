<#
.SYNOPSIS
    Installs or upgrades CS Powerhouse Site Ops. Run by "Install CS Powerhouse Site Ops.cmd".
.DESCRIPTION
    Finds Python 3.12 or newer. When it is missing, offers to install it with winget (asking first)
    and otherwise opens the download page. Then hands over to installer\site_ops_installer.py, which
    makes a private environment, installs the packages and the browser, sets up the first configuration,
    writes the Start menu shortcuts and opens the dashboard already signed in.
#>
param(
    [string]$InstallDir = "",
    [int]$Port = 0,
    [switch]$Yes,
    [switch]$NoStart,
    [switch]$NoBrowser,
    [ValidateSet("", "yes", "no")][string]$DesktopShortcut = ""
)
$ErrorActionPreference = "Stop"
$MinimumVersion = [version]"3.12"
$PythonDownloadPage = "https://www.python.org/downloads/windows/"
$WingetPackage = "Python.Python.3.12"

function Confirm-Step([string]$Question) {
    if ($Yes -or [Console]::IsInputRedirected) {
        Write-Host "$Question [Y/n] -> yes (no one to ask)"
        return $true
    }
    $answer = Read-Host "$Question [Y/n]"
    return ($answer -eq "" -or $answer -match "^(y|yes)$")
}

function Get-PythonVersion([string]$Command, [string[]]$Prefix) {
    # Run it rather than trust its name: the Microsoft Store's python.exe is a stub that opens the Store.
    try {
        $text = & $Command @Prefix -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and "$text" -match "^\d+\.\d+$") { return [version]"$text" }
    } catch { return $null }
    return $null
}

function Find-Python {
    $candidates = @()
    foreach ($tag in "3.14", "3.13", "3.12") { $candidates += ,@("py", @("-$tag")) }
    $candidates += ,@("py", @("-3"))
    $candidates += ,@("python", @())
    $candidates += ,@("python3", @())
    foreach ($folder in @("$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles")) {
        if (Test-Path $folder) {
            Get-ChildItem $folder -Directory -Filter "Python3*" -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending | ForEach-Object { $candidates += ,@("$($_.FullName)\python.exe", @()) }
        }
    }
    foreach ($candidate in $candidates) {
        $command = $candidate[0]; $prefix = [string[]]$candidate[1]
        if (-not (Get-Command $command -ErrorAction SilentlyContinue) -and -not (Test-Path $command)) { continue }
        $version = Get-PythonVersion $command $prefix
        if ($version -and $version -ge $MinimumVersion) {
            return (& $command @prefix -c "import sys; print(sys.executable)").Trim()
        }
    }
    return $null
}

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

function Install-PythonWithWinget {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { return $false }
    Write-Host ""
    Write-Host "Python $MinimumVersion or newer is needed and was not found on this computer."
    Write-Host "winget (Windows' own installer) can install it for you; it adds Python for your account only."
    if (-not (Confirm-Step "Install Python with winget now?")) { return $false }
    $common = @("install", "--id", $WingetPackage, "-e", "--source", "winget", "--silent",
                "--accept-package-agreements", "--accept-source-agreements")
    & winget @common "--scope" "user"
    if ($LASTEXITCODE -ne 0) { & winget @common }
    Update-SessionPath
    return $true
}

function Stop-WithDownloadPage {
    Write-Host ""
    Write-Host "Install Python $MinimumVersion or newer from $PythonDownloadPage"
    Write-Host "(tick 'Add python.exe to PATH' in its installer), then run this installer again."
    if (-not $Yes -and -not [Console]::IsInputRedirected) { Start-Process $PythonDownloadPage }
    exit 2
}

$python = Find-Python
if (-not $python) {
    if (Install-PythonWithWinget) { $python = Find-Python }
    if (-not $python) { Stop-WithDownloadPage }
}

$installer = Join-Path $PSScriptRoot "site_ops_installer.py"
$arguments = @($installer, "install")
if ($InstallDir) { $arguments += @("--install-dir", $InstallDir) }
if ($Port -gt 0) { $arguments += @("--port", "$Port") }
if ($Yes) { $arguments += "--yes" }
if ($NoStart) { $arguments += "--no-start" }
if ($NoBrowser) { $arguments += "--no-browser" }
if ($DesktopShortcut) { $arguments += @("--desktop-shortcut", $DesktopShortcut) }
& $python @arguments
exit $LASTEXITCODE
