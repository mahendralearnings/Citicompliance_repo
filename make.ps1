# CitiCompli AI — PowerShell Dev Script
# Usage: .\make.ps1 <command>
# Example: .\make.ps1 up

param(
    [Parameter(Mandatory=$true)]
    [string]$Command
)

switch ($Command) {

    # ── Infrastructure ────────────────────────────────────────────────────────
    "up" {
        Write-Host "Starting CitiCompli local stack..." -ForegroundColor Cyan
        docker compose -f docker/docker-compose.yml up -d
        Write-Host "Waiting for services to be ready..." -ForegroundColor Yellow
        Start-Sleep -Seconds 8
        Write-Host ""
        Write-Host "Stack ready!" -ForegroundColor Green
        Write-Host "  API       -> http://localhost:8000"
        Write-Host "  Neo4j     -> http://localhost:7474  (neo4j / citicompli_dev)"
        Write-Host "  ES        -> http://localhost:9200"
        Write-Host "  Postgres  -> localhost:5432"
    }

    "down" {
        Write-Host "Stopping CitiCompli stack..." -ForegroundColor Yellow
        docker compose -f docker/docker-compose.yml down
    }

    "logs" {
        docker compose -f docker/docker-compose.yml logs -f
    }

    # ── Python ────────────────────────────────────────────────────────────────
    "install" {
        Write-Host "Installing dependencies with uv..." -ForegroundColor Cyan
        uv sync
    }

    "dev" {
        Write-Host "Starting FastAPI dev server on :8000..." -ForegroundColor Cyan
        uv run uvicorn citicompli.api.main:app --host 0.0.0.0 --port 8000 --reload --log-level info
    }

    # ── Graph (Week 2) ────────────────────────────────────────────────────────
    "graph-init" {
        Write-Host "Initialising Neo4j schema..." -ForegroundColor Cyan
        uv run python scripts/init_graph.py
    }

    "graph-seed" {
        Write-Host "Seeding knowledge graph with Basel III demo data..." -ForegroundColor Cyan
        uv run python scripts/seed_graph.py
    }

    "graph-browser" {
        Write-Host "Neo4j Browser -> http://localhost:7474" -ForegroundColor Green
        Write-Host "Login: neo4j / citicompli_dev" -ForegroundColor Green
        Write-Host ""
        Write-Host "Demo query (full impact chain):" -ForegroundColor Yellow
        Write-Host "MATCH path = (r:Regulation {id:'FED-2025-CAP-047'})-[*..4]->(t:Team) RETURN path"
        Start-Process "http://localhost:7474"
    }

    # ── Evaluation ────────────────────────────────────────────────────────────
    "eval" {
        Write-Host "Running RAGAS evaluation..." -ForegroundColor Cyan
        uv run python scripts/run_eval.py
    }

    # ── Code quality ──────────────────────────────────────────────────────────
    "lint" {
        uv run ruff check src/ scripts/
        uv run ruff format --check src/ scripts/
    }

    "format" {
        uv run ruff format src/ scripts/
        uv run ruff check --fix src/ scripts/
    }

    # ── Health check ──────────────────────────────────────────────────────────
    "health" {
        Write-Host "Checking service health..." -ForegroundColor Cyan
        try {
            $response = Invoke-RestMethod -Uri "http://localhost:8000/health/ready" -Method Get
            $response | ConvertTo-Json -Depth 3
        } catch {
            Write-Host "API not reachable. Is the stack running? Try: .\make.ps1 up" -ForegroundColor Red
        }
    }

    # ── Database shells ───────────────────────────────────────────────────────
    "db-shell" {
        docker exec -it citicompli_postgres psql -U citicompli -d citicompli
    }

    "neo4j-shell" {
        docker exec -it citicompli_neo4j cypher-shell -u neo4j -p citicompli_dev
    }

    # ── Cleanup ───────────────────────────────────────────────────────────────
    "clean" {
        Write-Host "Cleaning build artifacts..." -ForegroundColor Yellow
        Get-ChildItem -Recurse -Directory -Name "__pycache__" | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Get-ChildItem -Recurse -Filter "*.pyc" | Remove-Item -Force -ErrorAction SilentlyContinue
        Remove-Item -Recurse -Force ".coverage", "htmlcov", ".pytest_cache", ".ruff_cache", ".mypy_cache" -ErrorAction SilentlyContinue
        Write-Host "Clean done." -ForegroundColor Green
    }

    # ── Help ──────────────────────────────────────────────────────────────────
    "help" {
        Write-Host ""
        Write-Host "CitiCompli AI — Available Commands" -ForegroundColor Cyan
        Write-Host "─────────────────────────────────────────────"
        Write-Host "  .\make.ps1 up           Start full Docker stack"
        Write-Host "  .\make.ps1 down         Stop Docker stack"
        Write-Host "  .\make.ps1 install      Install Python dependencies (uv sync)"
        Write-Host "  .\make.ps1 dev          Start FastAPI dev server"
        Write-Host "  .\make.ps1 graph-init   Create Neo4j schema + indexes"
        Write-Host "  .\make.ps1 graph-seed   Load Basel III demo data"
        Write-Host "  .\make.ps1 graph-browser Open Neo4j browser + show demo query"
        Write-Host "  .\make.ps1 eval         Run RAGAS evaluation"
        Write-Host "  .\make.ps1 health       Check all service health"
        Write-Host "  .\make.ps1 lint         Run ruff linter"
        Write-Host "  .\make.ps1 format       Auto-format code"
        Write-Host "  .\make.ps1 db-shell     PostgreSQL shell"
        Write-Host "  .\make.ps1 neo4j-shell  Neo4j Cypher shell"
        Write-Host "  .\make.ps1 clean        Remove build artifacts"
        Write-Host ""
    }

    default {
        Write-Host "Unknown command: $Command" -ForegroundColor Red
        Write-Host "Run: .\make.ps1 help" -ForegroundColor Yellow
    }
}
