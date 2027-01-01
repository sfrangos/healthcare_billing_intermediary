$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. "$PSScriptRoot/../ops/Policy.ps1"

function Assert-Rejected([scriptblock]$Action, [string]$Expected) {
    try { & $Action } catch {
        if ($_.Exception.Message -eq $Expected) { return }
        throw
    }
    throw "Expected failure: $Expected"
}

$state = @{ VolumeStatus = 'FullyEncrypted'; ProtectionStatus = 'On'; EncryptionPercentage = 100; LockStatus = 'Unlocked' }
Test-BillingEncryption $state
foreach ($field in $state.Keys) {
    $bad = $state.Clone()
    $bad[$field] = 'Unknown'
    Assert-Rejected { Test-BillingEncryption $bad } 'Encryption'
}

$env:HBI_OPERATOR = 'S-1-5-21-100-200-300-1001'
$item = [PSCustomObject]@{ FullName = 'fixture'; Attributes = 0; PSIsContainer = $false }
$aclFixture = [Security.AccessControl.FileSecurity]::new()
$aclFixture.SetOwner([Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))
function Get-Acl([string]$LiteralPath) { return $aclFixture }
function Set-FixtureAccess([string]$Sid, [string]$Rights) {
    $aclFixture.SetAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
        [Security.Principal.SecurityIdentifier]::new($Sid), [Security.AccessControl.FileSystemRights]$Rights,
        [Security.AccessControl.AccessControlType]::Allow
    ))
}

Set-FixtureAccess $env:HBI_OPERATOR 'ReadAndExecute'
Test-BillingAccess $item $true
Assert-Rejected { Test-BillingAccess $item $false } 'Missing operator rights'
$savedAcl = $aclFixture
$dirAcl = [Security.AccessControl.DirectorySecurity]::new()
$dirAcl.SetSecurityDescriptorSddlForm("O:BAD:(A;;FRFX;;;$($env:HBI_OPERATOR))(A;OICIIO;GRGX;;;$($env:HBI_OPERATOR))")
$aclFixture = $dirAcl
Test-BillingAccess $item $true
foreach ($badSddl in @('GW', 'GA')) {
    $dirAcl.SetSecurityDescriptorSddlForm("O:BAD:(A;;FRFX;;;$($env:HBI_OPERATOR))(A;OICIIO;$badSddl;;;$($env:HBI_OPERATOR))")
    Assert-Rejected { Test-BillingAccess $item $true } 'Writable code'
}
$aclFixture = $savedAcl
Set-FixtureAccess $env:HBI_OPERATOR 'Modify'
Test-BillingAccess $item $false
Assert-Rejected { Test-BillingAccess $item $true } 'Writable code'
Set-FixtureAccess 'S-1-1-0' 'Read'
Assert-Rejected { Test-BillingAccess $item $false } 'Unexpected principal'
$item.Attributes = [IO.FileAttributes]::ReparsePoint
Assert-Rejected { Test-BillingAccess $item $false } 'Link'

$claimTypes = 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/denyonlysid',
    'http://schemas.microsoft.com/ws/2008/06/identity/claims/groupsid'
foreach ($type in $claimTypes) {
    $claims = @([Security.Claims.Claim]::new($type, 'S-1-5-32-545'), [Security.Claims.Claim]::new($type, 'S-1-5-32-544'))
    if (!(Test-BillingAdminMember $claims)) { throw "Missed administrator membership in $type" }
    if (Test-BillingAdminMember @($claims[0])) { throw 'Ordinary user treated as an administrator' }
}
Test-BillingIdentity $false $false $false $env:HBI_OPERATOR
Test-BillingIdentity $true $true $true 'S-1-5-21-100-200-300-500'
Assert-Rejected { Test-BillingIdentity $true $false $true $env:HBI_OPERATOR } 'Administrator required'
Assert-Rejected { Test-BillingIdentity $false $false $true $env:HBI_OPERATOR } 'Use the assigned standard account'
Assert-Rejected { Test-BillingIdentity $false $true $true $env:HBI_OPERATOR } 'Use the assigned standard account'
Assert-Rejected { Test-BillingIdentity $false $false $false 'S-1-5-21-100-200-300-1002' } 'Use the assigned standard account'
Write-Output 'Windows policy fixtures passed.'
