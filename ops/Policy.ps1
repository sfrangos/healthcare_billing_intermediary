function Test-BillingIdentity([bool]$Admin, [bool]$Elevated, [bool]$InAdminGroup, [string]$UserSid) {
    if ($Admin) {
        if (!$Elevated) { throw 'Administrator required' }
    } elseif ($Elevated -or $InAdminGroup -or $UserSid -ne $env:HBI_OPERATOR) {
        throw 'Use the assigned standard account'
    }
}

function Test-BillingAdminMember($Claims) {
    # WindowsIdentity.Groups omits the deny-only Administrators group of a non-elevated UAC token. Claims keeps it.
    return @($Claims | Where-Object { $_.Value -eq 'S-1-5-32-544' }).Count -gt 0
}

function Test-BillingAccess($Item, [bool]$Code) {
    if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Link' }
    $acl = Get-Acl -LiteralPath $Item.FullName
    $trusted = @('S-1-5-18', 'S-1-5-32-544')
    if (!$Code) { $trusted += $env:HBI_OPERATOR }
    if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin $trusted) { throw 'Owner' }

    $rights = 0
    foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        $sid = $rule.IdentityReference.Value
        if ($rule.AccessControlType -ne 'Allow') { throw 'Review deny rules' }
        if ($sid -eq $env:HBI_OPERATOR) {
            # Allow generic read/execute bits used by Windows InheritOnly ACEs while rejecting any write/all bits.
            $allowed = [int][Security.AccessControl.FileSystemRights]'ReadAndExecute, Synchronize' -bor -2147483648 -bor 0x20000000
            if ($Code -and ([int]$rule.FileSystemRights -band (-bnot $allowed))) { throw 'Writable code' }
            if (!($rule.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly)) {
                $rights = $rights -bor [int]$rule.FileSystemRights
            }
        } elseif ($sid -notin $trusted) { throw 'Unexpected principal' }
    }
    $required = if ($Code) { [Security.AccessControl.FileSystemRights]::ReadAndExecute }
                else { [Security.AccessControl.FileSystemRights]::Modify }
    if (($rights -band [int]$required) -ne [int]$required) { throw 'Missing operator rights' }
    if ($Item.PSIsContainer) {
        foreach ($child in Get-ChildItem -Force -LiteralPath $Item.FullName) {
            Test-BillingAccess $child $Code
        }
    }
}

function Test-BillingEncryption($State) {
    if ($State.VolumeStatus -ne 'FullyEncrypted' -or $State.ProtectionStatus -ne 'On' -or
        $State.EncryptionPercentage -ne 100 -or $State.LockStatus -ne 'Unlocked') { throw 'Encryption' }
}
