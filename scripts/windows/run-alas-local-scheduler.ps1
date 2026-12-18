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
$schedule = @()
if ($managed) {
    $runtimePath = Join-Path $bundleRoot $manifest.runtime_config
    $sessionPath = Join-Path (Split-Path -Parent $runtimePath) 'operator-current.json'
    $configPath = Join-Path $manifest.alas_root ("config\" + $manifest.scheduler_config + '.json')
    if ($Status -or $RequestStop) {
        $session = $null
        $receipt = $null
        $running = $false
        if (Test-Path -LiteralPath $sessionPath -PathType Leaf) {
            $session = Get-Content -Raw -Encoding UTF8 -LiteralPath $sessionPath | ConvertFrom-Json
            $receipt = Get-Content -Raw -Encoding UTF8 -LiteralPath $session.output | ConvertFrom-Json
            $running = !$receipt.terminal -and $null -ne (Get-Process -Id $session.pid -ErrorAction SilentlyContinue)
        }
        if ($RequestStop) {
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
    }
    if ($Status) {
        $lastCommand = $null
        $passed = $null
        if ($receipt.tasks) { $lastCommand = $receipt.tasks[-1].command }
        if ($receipt.terminal) { $passed = $receipt.passed }
        [ordered]@{
            running = $running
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
            stop_requested = [bool]($session -and (Test-Path -LiteralPath $session.stop_file))
            stop_reason = $receipt.cooperative_stop_request.reason
            schedule = $schedule
        } | ConvertTo-Json -Depth 5
        return
    }
    $RestartBeforeLoop = $true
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
}
if ($managed) {
    $runnerArguments += @('--runtime-config', $runtimePath)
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
foreach ($budget in $manifest.scheduler_budgets) {
    $runnerArguments += @('--budget', [string]$budget)
}

if ($Plan) {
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
