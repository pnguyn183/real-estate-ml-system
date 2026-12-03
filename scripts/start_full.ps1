$ErrorActionPreference = 'Stop'

$settings = @{
    AI_ENABLED = 'true'
    AI_FALLBACK_ENABLED = 'true'
    CONTROL_ENABLED = 'true'
    CONTROL_SOURCE_TOPIC = 'real_estate_raw'
    CRAWL_ENABLED = 'true'
    STRESS_ENABLED = 'true'
    STRESS_RUN_ID = 'full-' + [Guid]::NewGuid().ToString('N')
    STRESS_LOAD_PROFILE = 'normal'
    STRESS_MULTIPLIER = '1'
    STRESS_RATE_PER_SECOND = '1'
    STRESS_DURATION_SECONDS = '60'
    STRESS_MAX_RECORDS = '60'
}

$previous = @{}
Push-Location (Join-Path $PSScriptRoot '..')
try {
    foreach ($name in $settings.Keys) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $settings[$name], 'Process')
    }

    python -c 'import confluent_kafka, dotenv, prometheus_client, psutil, requests'
    if ($LASTEXITCODE -ne 0) {
        throw 'Install the host dependencies with python -m pip install -r requirements.txt.'
    }

    docker compose -f docker-compose.yml -f docker-compose.full.yml up -d --wait --wait-timeout 240
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker Compose did not bring the stack to a ready state.'
    }

    Write-Host 'Frontend: http://localhost:3000'
    Write-Host 'API: http://localhost:8000/docs'
    Write-Host 'Keep this terminal open for LLM Feedback Control.'
    python -m agents.control_agent --apply
    if ($LASTEXITCODE -ne 0) {
        throw "LLM Feedback Control exited with code $LASTEXITCODE."
    }
}
finally {
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
    }
    Pop-Location
}
