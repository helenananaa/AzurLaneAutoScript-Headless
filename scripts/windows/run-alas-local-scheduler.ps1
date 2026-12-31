[CmdletBinding(DefaultParameterSetName = 'Bounded')]
param(
    [Parameter(Mandatory = $true)]
    [string]$BundleDirectory,

    [Parameter(ParameterSetName = 'Bounded')]
    [ValidateRange(1, 2147483647)]
    [int]$MaxTasks = 3,

    [Parameter(Mandatory = $true, ParameterSetName = 'Continuous')]
    [switch]$Continuous,

    [Parameter(Mandatory = $true, ParameterSetName = 'Status')]
    [switch]$Status,
    [Parameter(Mandatory = $true, ParameterSetName = 'RequestStop')]
    [switch]$RequestStop,

    [switch]$RestartBeforeLoop,
    [switch]$EnDaily,
    [switch]$ContinueAfterFailure,
    [string]$StopFile,
    [string]$StopAt,
    [string]$Output,
    [Parameter(ParameterSetName = 'Bounded')]
    [Parameter(ParameterSetName = 'Continuous')]
    [switch]$Plan
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$bundleRoot = (Resolve-Path -LiteralPath $BundleDirectory).Path
$manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $bundleRoot 'manifest.json') | ConvertFrom-Json
$runner = Join-Path $repoRoot 'scripts\python\run_alas_configured_scheduler_live.py'
$managed = $manifest.scheduler_managed -is [bool] -and $manifest.scheduler_managed
if ($EnDaily) {
    $daily = $manifest.scheduler_en_daily
    if (!$managed -or !$manifest.scheduler_en_restart_profile -or !$daily.profile -or
        !$daily.config -or $daily.config -eq $manifest.scheduler_config) {
        throw 'This bundle has no isolated EN daily configuration.'
    }
    $manifest.scheduler_config = $daily.config
    $manifest.scheduler_seed = $daily.config
    $manifest.scheduler_en_restart_profile = $daily.profile
    $manifest.scheduler_budgets = @($daily.budgets)
    if ($daily.opsi_limits) {
        $manifest | Add-Member -Force -NotePropertyName scheduler_opsi_limits -NotePropertyValue $daily.opsi_limits
    }
}
$nativeTasks = $managed -and $Continuous
$schedule = @()
if ($managed) {
    $runtimePath = Join-Path $bundleRoot $manifest.runtime_config
    $sessionPath = Join-Path (Split-Path -Parent $runtimePath) 'operator-current.json'
    $configPath = Join-Path $manifest.alas_root ("config\" + $manifest.scheduler_config + '.json')
    if ($Status -or $RequestStop) {
        $session = $null
        $receipt = $null
        $running = $false
        $state = 'idle'
        $sessionError = $null
        $stopRequested = $false
        if (Test-Path -LiteralPath $sessionPath -PathType Leaf) {
            try {
                $published = (Get-Item -LiteralPath $sessionPath).LastWriteTimeUtc
                $session = Get-Content -Raw -Encoding UTF8 -LiteralPath $sessionPath | ConvertFrom-Json
                if ($session.output -isnot [string] -or !$session.output -or
                        $session.stop_file -isnot [string] -or !$session.stop_file -or
                        ($session.pid -isnot [int] -and $session.pid -isnot [long]) -or $session.pid -le 0) {
                    throw 'Incomplete scheduler session'
                }
                $receipt = Get-Content -Raw -Encoding UTF8 -LiteralPath $session.output | ConvertFrom-Json
                if ($receipt.terminal -isnot [bool] -or
                    ($receipt.stop_file -and $receipt.stop_file -ne $session.stop_file) -or
                    ($receipt.run_config -and $receipt.run_config -ne $session.run_config) -or
                    ($receipt.serial -and $receipt.serial -ne $session.serial)) {
                    throw 'Scheduler receipt does not match this session'
                }
                $stopRequested = Test-Path -LiteralPath $session.stop_file -PathType Leaf
                if ($receipt.terminal) {
                    # A successful cleanup of an attached instance leaves it running.
                    if ($receipt.cleanup_error -or $receipt.project_cleanup_error -or
                            $receipt.project.cleanup_completed -isnot [bool] -or !$receipt.project.cleanup_completed) {
                        $state = 'cleanup_unconfirmed'
                    } elseif ($receipt.project.owned -isnot [bool]) {
                        $state = 'finished'
                    } elseif ($receipt.project.owned) {
                        $state = 'stopped'
                    } else {
                        $state = 'released'
                    }
                } else {
                    # The runner publishes operator-current.json after it starts.
                    # A newer process with the same PID cannot own this session.
                    $owner = Get-Process -Id $session.pid -ErrorAction SilentlyContinue
                    $running = $null -ne $owner -and $owner.StartTime.ToUniversalTime() -le $published
                    if (!$running) {
                        $state = 'interrupted'
                    } elseif ($stopRequested -or $receipt.cooperative_stop_request.reason) {
                        $state = 'stopping'
                    } else {
                        $state = 'running'
                    }
                }
            } catch {
                $running = $null
                $receipt = $null
                $state = 'unknown'
                $sessionError = $_.Exception.Message
            }
        }
        if ($RequestStop) {
            if ($sessionError) { throw "Cannot verify the scheduler session. $sessionError" }
            if (!$running) { throw 'No active managed scheduler in this bundle.' }
            if (!(Test-Path -LiteralPath $session.stop_file)) {
                [IO.File]::Open($session.stop_file, 'CreateNew', 'Write').Dispose()
            }
            Write-Output "Stop requested at the next native boundary. Receipt: $($session.output)"
            return
        }
    }
    if ($Status -or $Plan) {
        $saved = Get-Content -Raw -Encoding UTF8 -LiteralPath $configPath | ConvertFrom-Json
        $schedule = @(foreach ($property in $saved.PSObject.Properties) {
            $task = $property.Value.Scheduler
            if ($task.Enable -eq $true) {
                [ordered]@{ task = $property.Name; next_run = $task.NextRun }
            }
        })
        $allowanceDate = (Get-Date).ToString('yyyy-MM-dd')
        $allowances = Join-Path (Split-Path -Parent $runtimePath) ('opsi-allowances\' + $manifest.scheduler_config)
        $reserved = @(foreach ($command in $manifest.scheduler_opsi_limits.daily_purchases) {
            if ($command -in @('opsi_shop', 'opsi_voucher', 'opsi_archive', 'opsi_daily') -and
                    (Test-Path -LiteralPath (Join-Path $allowances "$allowanceDate-$command.json"))) {
                $command
            }
        })
        $opsiStatus = [ordered]@{
            last_zone = $saved.OpsiExplore.OpsiExplore.LastZone
            purchase_date = $allowanceDate
            reserved = $reserved
        }
        if ($manifest.scheduler_opsi_limits.abyssal_cycles -eq 1) {
            $opsiStatus.abyssal_reserved = Test-Path -LiteralPath (Join-Path $allowances "$allowanceDate-opsi_abyssal.json")
        }
        if ($manifest.scheduler_opsi_limits.stronghold_cycles -eq 1) {
            $opsiStatus.stronghold_reserved = Test-Path -LiteralPath (Join-Path $allowances "$allowanceDate-opsi_stronghold.json")
        }
        if ($manifest.scheduler_opsi_limits.month_boss_cycles -eq 1) {
            $opsiStatus.month_boss_reserved = Test-Path -LiteralPath (Join-Path $allowances "$allowanceDate-opsi_month_boss.json")
        }
        if ($manifest.scheduler_opsi_limits.obscure_cycles -eq 1) {
            $opsiStatus.obscure_reserved = Test-Path -LiteralPath (Join-Path $allowances "$allowanceDate-opsi_obscure.json")
        }
        if ($EnDaily -and $daily.opsi_limits) {
            $exchangeDirectory = Join-Path $bundleRoot 'en-exchanges'
            $opsiStatus = [ordered]@{
                last_zone = $saved.OpsiExplore.OpsiExplore.LastZone
                exchange_mode = 'verified_per_transaction'
                pending = @(foreach ($command in @('opsi_shop', 'opsi_voucher', 'opsi_archive')) {
                    if (Test-Path -LiteralPath (Join-Path $exchangeDirectory "$command.pending.json")) {
                        $command
                    }
                })
            }
        }
    }
    if ($Status) {
        $lastCommand = $null
        $passed = $null
        if ($receipt.tasks) { $lastCommand = $receipt.tasks[-1].command }
        if ($receipt.terminal) { $passed = $receipt.passed }
        [ordered]@{
            running = $running
            session_state = $state
            session_error = $sessionError
            session = $session
            terminal = $receipt.terminal
            passed = $passed
            last_command = $lastCommand
            task_count = @($receipt.tasks | Where-Object { $null -ne $_ }).Count
            failed_commands = @($receipt.tasks | Where-Object { $_.terminal -and $_.return -ne $true } |
                ForEach-Object { $_.command })
            project_cleanup_completed = $receipt.project.cleanup_completed
            project_owned = $receipt.project.owned
            error = $receipt.error.message
            project_cleanup_error = $receipt.project_cleanup_error
            stop_at = $receipt.stop_at
            stop_requested = $stopRequested
            stop_reason = $receipt.cooperative_stop_request.reason
            schedule = $schedule
            opsi = $opsiStatus
            opsi_limits = $receipt.opsi_limits
        } | ConvertTo-Json -Depth 5
        return
    }
    # Only bounded qualification runs require a fresh login. In daily use the
    # runner probes the selected instance after acquiring its endpoint lock.
    if (!$nativeTasks) { $RestartBeforeLoop = $true }
    if (!$PSBoundParameters.ContainsKey('StopAt') -and $manifest.scheduler_stop_local) {
        $clock = [datetime]::ParseExact($manifest.scheduler_stop_local, 'HH:mm', [cultureinfo]::InvariantCulture)
        $StopAt = [datetimeoffset]::new([datetime]::Today.Add($clock.TimeOfDay)).ToString('o')
    }
} elseif ($Status -or $RequestStop) {
    throw 'Status and RequestStop require a managed scheduler bundle.'
}
if ([string]::IsNullOrWhiteSpace($Output)) {
    $Output = Join-Path $bundleRoot ('operator-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.json')
}
if ($managed -and [string]::IsNullOrWhiteSpace($StopFile)) {
    $StopFile = $Output + '.stop'
}

# Delegate task selection, timing, persistence and recovery to the existing runner.
$runnerArguments = @(
    $runner,
    '--alas-root', [string]$manifest.alas_root,
    '--seed-config', [string]$manifest.scheduler_seed,
    '--persistent-config', [string]$manifest.scheduler_config,
    '--driver-revision', [string]$manifest.observer.revision,
    '--output', $Output
)
if ($Continuous) {
    $runnerArguments += '--continuous'
} else {
    $runnerArguments += @('--max-tasks', [string]$MaxTasks)
}
if ($RestartBeforeLoop) {
    $runnerArguments += '--restart-before-loop'
} elseif ($nativeTasks) {
    # Existing console processes require a declared restart policy in -Plan.
    $runnerArguments += @('--restart-before-loop', 'if-missing')
}
if ($managed) {
    $runnerArguments += @('--runtime-config', $runtimePath)
    if ($manifest.scheduler_en_restart_profile) {
        $runnerArguments += @('--en-restart-profile', (Join-Path $bundleRoot $manifest.scheduler_en_restart_profile))
        if (!$EnDaily -and !$Continuous -and $MaxTasks -eq 2) {
            $runnerArguments += '--verify-en-restart'
        }
    }
}
if ($ContinueAfterFailure) {
    $runnerArguments += '--continue-after-failure'
}
if (-not [string]::IsNullOrWhiteSpace($StopFile)) {
    $runnerArguments += @('--stop-file', [IO.Path]::GetFullPath($StopFile))
}
if ($PSBoundParameters.ContainsKey('StopAt') -or $StopAt) {
    # Preserve the explicit UTC offset for the runner's existing ISO parser.
    $runnerArguments += @('--stop-at', $StopAt)
}
if ($nativeTasks) {
    $runnerArguments += '--native-task-settings'
} else {
    foreach ($budget in $manifest.scheduler_budgets) {
        $runnerArguments += @('--budget', [string]$budget)
    }
    if ($manifest.scheduler_opsi_limits) {
        $runnerArguments += @('--opsi-limits', ($manifest.scheduler_opsi_limits | ConvertTo-Json -Compress -Depth 4))
    }
}
if ($null -ne $manifest.scheduler_cn_login_server) {
    if (!$managed -or $EnDaily -or $manifest.scheduler_cn_login_server -isnot [string] -or
            [string]::IsNullOrWhiteSpace($manifest.scheduler_cn_login_server)) {
        throw 'Invalid managed CN login server setting'
    }
    $runnerArguments += @('--cn-login-server', $manifest.scheduler_cn_login_server)
}

if ($Plan) {
    $planLimits = $null
    if (!$nativeTasks) { $planLimits = $manifest.scheduler_opsi_limits }
    [ordered]@{
        repository = $repoRoot
        executable = $manifest.python
        arguments = $runnerArguments
        adb_directory = $manifest.adb_directory
        managed = $managed
        persistent_config = $manifest.scheduler_config
        config_path = $configPath
        runtime_config = $runtimePath
        schedule = $schedule
        opsi = $opsiStatus
        native_task_settings = $nativeTasks
        opsi_limits = $planLimits
        stop_at = $StopAt
        output = $Output
        executes_game = $false
    } | ConvertTo-Json -Depth 4
    return
}

$savedPath = $env:PATH
$savedEncoding = $env:PYTHONIOENCODING
try {
    if (-not [string]::IsNullOrWhiteSpace($manifest.adb_directory)) {
        $env:PATH = [string]$manifest.adb_directory + [IO.Path]::PathSeparator + $env:PATH
    }
    $env:PYTHONIOENCODING = 'utf-8'
    & ([string]$manifest.python) @runnerArguments
    $runnerExitCode = $LASTEXITCODE
} finally {
    $env:PATH = $savedPath
    $env:PYTHONIOENCODING = $savedEncoding
}
exit $runnerExitCode
