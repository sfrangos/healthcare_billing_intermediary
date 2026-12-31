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
Set-FixtureAccess $env:HBI_OPERATOR 'Modify'
Test-BillingAccess $item $false
Assert-Rejected { Test-BillingAccess $item $true } 'Writable code'
Set-FixtureAccess 'S-1-1-0' 'Read'
Assert-Rejected { Test-BillingAccess $item $false } 'Unexpected principal'
$item.Attributes = [IO.FileAttributes]::ReparsePoint
Assert-Rejected { Test-BillingAccess $item $false } 'Link'
Write-Output 'Windows policy fixtures passed.'
