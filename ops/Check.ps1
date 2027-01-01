param([switch]$Admin)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

. "$PSScriptRoot/Policy.ps1"

try {
    $step = 'Windows identity'
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    $elevated = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    $adminSid = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
    $inAdminGroup = $elevated -or $identity.Groups.Contains($adminSid)
    Test-BillingIdentity $Admin.IsPresent $elevated $inAdminGroup $identity.User.Value

    $step = 'NTFS storage and permissions'
    $volumes = @($env:SystemDrive)
    foreach ($folder in @($env:HBI_RELEASES, $env:HBI_DATA, $env:HBI_VAULT)) {
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($folder))
        if ($drive.DriveType -ne 'Fixed' -or $drive.DriveFormat -ne 'NTFS') { throw 'Storage' }
        $volumes += $drive.Name.Substring(0, 2)
        Test-BillingAccess (Get-Item -LiteralPath $folder -Force) ($folder -eq $env:HBI_RELEASES)
    }

    $step = 'Application log source'
    if (!(Test-Path -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Services\EventLog\Application\BillingIntermediary')) {
        throw 'Missing event source'
    }
    if ($Admin) {
        $step = 'BitLocker'
        foreach ($volume in ($volumes | Sort-Object -Unique)) {
            $state = Get-BitLockerVolume -MountPoint $volume
            Test-BillingEncryption $state
        }
        Write-Output 'Administrative checks passed. Verify the operator session, audit forwarding and restore drill separately.'
    }
} catch {
    [Console]::Error.WriteLine("Workstation check failed at $step.")
    exit 1
}
