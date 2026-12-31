param([switch]$ProbeOnly, [string]$RuntimeRoot, [Alias("Port")][int]$ProbePort = 8488)

# Read-only accidental-collision screening; these public fields do not authenticate a process.
function Get-AnisGuardBackendIdentity([string]$Root) {
    return @{product='anisguard';schema_version=1;backend='powershell';runtime_root=[IO.Path]::GetFullPath($Root).TrimEnd([IO.Path]::DirectorySeparatorChar)}
}

function Get-AnisGuardBackendState([int]$BackendPort, [string]$Root, [int]$TimeoutMilliseconds=1000) {
    $occupied=$false
    try {
        $checkedViaKernelTable=$false
        if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
            try {
                $listeners=[Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
                $v4Occupied=$false
                $v6Occupied=$false
                foreach ($ep in $listeners) {
                    if ($ep.Port -ne $BackendPort) { continue }
                    if ($ep.Address.Equals([Net.IPAddress]::Loopback) -or $ep.Address.Equals([Net.IPAddress]::Any)) {
                        $v4Occupied=$true
                    } elseif ($ep.Address.Equals([Net.IPAddress]::IPv6Loopback) -or $ep.Address.Equals([Net.IPAddress]::IPv6Any)) {
                        $v6Occupied=$true
                    }
                }
                $checkedViaKernelTable=$true
                if ($v4Occupied) {
                    $occupied=$true
                } elseif ($v6Occupied) {
                    return 'unverified'
                } else {
                    return 'absent'
                }
            } catch {
                $checkedViaKernelTable=$false
            }
        }
        if (-not $checkedViaKernelTable) {
            $connectTimeout=if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { [Math]::Max($TimeoutMilliseconds, 5000) } else { $TimeoutMilliseconds }
            $addresses=@([Net.IPAddress]::Loopback, [Net.IPAddress]::IPv6Loopback)
            foreach ($address in $addresses) {
                $connection=$null
                $pending=$null
                try {
                    $connection=New-Object Net.Sockets.TcpClient($address.AddressFamily)
                    $pending=$connection.BeginConnect($address,$BackendPort,$null,$null)
                    if (-not $pending.AsyncWaitHandle.WaitOne($connectTimeout)) { return 'unverified' }
                    $connection.EndConnect($pending)
                    if ($address.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { return 'unverified' }
                    $occupied=$true
                    break
                } catch {
                    $failure=$_.Exception
                    while ($failure.InnerException) { $failure=$failure.InnerException }
                    $optionalV6=$address.AddressFamily -eq [Net.Sockets.AddressFamily]::InterNetworkV6 -and $failure -is [Net.Sockets.SocketException] -and $failure.SocketErrorCode -in @([Net.Sockets.SocketError]::AddressFamilyNotSupported,[Net.Sockets.SocketError]::AddressNotAvailable)
                    if (-not $optionalV6 -and ($failure -isnot [Net.Sockets.SocketException] -or $failure.SocketErrorCode -ne [Net.Sockets.SocketError]::ConnectionRefused)) { return 'unverified' }
                } finally {
                    if ($pending) { $pending.AsyncWaitHandle.Close() }
                    if ($connection) { $connection.Close() }
                }
            }
            if (-not $occupied) {
                if ($addresses.Count -gt 0) { return 'absent' }
                return 'unverified'
            }
        }
        $request=[Net.HttpWebRequest]::Create("http://127.0.0.1:$BackendPort/api/identity")
        $request.Proxy=$null
        $request.AllowAutoRedirect=$false
        $request.Timeout=$TimeoutMilliseconds
        $request.ReadWriteTimeout=$TimeoutMilliseconds
        $response=$null
        $stream=$null
        $bytes=New-Object IO.MemoryStream
        try {
            $response=$request.GetResponse()
            if ([int]$response.StatusCode -ne 200) { return 'unverified' }
            $stream=$response.GetResponseStream()
            $buffer=New-Object byte[] 1024
            $clock=[Diagnostics.Stopwatch]::StartNew()
            while (($count=$stream.Read($buffer,0,$buffer.Length)) -gt 0) {
                if ($bytes.Length+$count -gt 4096 -or $clock.ElapsedMilliseconds -ge $TimeoutMilliseconds) { return 'unverified' }
                $bytes.Write($buffer,0,$count)
            }
            $identity=(New-Object Text.UTF8Encoding($false,$true)).GetString($bytes.ToArray()) | ConvertFrom-Json -ErrorAction Stop
            if ($null -eq $identity -or $identity.product -cne 'anisguard' -or
                ($identity.schema_version -isnot [int] -and $identity.schema_version -isnot [long]) -or $identity.schema_version -ne 1 -or
                @('python','powershell') -cnotcontains $identity.backend -or $identity.runtime_root -isnot [string]) { return 'unverified' }
            $expected=[IO.Path]::GetFullPath($Root).TrimEnd([IO.Path]::DirectorySeparatorChar)
            $matches=if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { $identity.runtime_root -ieq $expected } else { $identity.runtime_root -ceq $expected }
            if (-not $matches) { return 'unverified' }
            return 'ready'
        } finally {
            if ($stream) { $stream.Dispose() }
            if ($response) { $response.Close() }
            $bytes.Dispose()
        }
    } catch { return 'unverified' }
}

if ($ProbeOnly) {
    $state=Get-AnisGuardBackendState $ProbePort $RuntimeRoot
    if ($state -ceq 'ready') { exit 0 }
    if ($state -ceq 'absent') { exit 3 }
    exit 4
}
