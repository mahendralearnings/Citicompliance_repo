# CitiCompli AI — Developer Makefile
.PHONY: up down install dev eval lint test clean

# ─── Infrastructure ──────────────────────────────────────────────────────────
up:
	@echo "Starting CitiCompli local stack..."
	docker compose -f docker/docker-compose.yml up -d
	@echo "Waiting for services..."
	@sleep 5
	@echo "Stack ready. API: http://localhost:8000 | Neo4j: http://localhost:7474 | ES: http://localhost:9200"

down:
	docker compose -f docker/docker-compose.yml down

logs:
	docker compose -f docker/docker-compose.yml logs -f

# ─── Python ──────────────────────────────────────────────────────────────────
install:
	uv sync

dev:
	uv run uvicorn citicompli.api.main:app \
		--host 0.0.0.0 --port 8000 \
		--reload \
		--log-level info

# ─── Evaluation (Week 1) ─────────────────────────────────────────────────────
eval:
	uv run python scripts/run_eval.py

eval-save:
	uv run python scripts/run_eval.py --save-report eval_results/$$(date +%Y-%m-%d).json

# ─── Code quality ────────────────────────────────────────────────────────────
lint:
	uv run ruff check src/ scripts/ tests/
	uv run ruff format --check src/ scripts/ tests/

format:
	uv run ruff format src/ scripts/ tests/
	uv run ruff check --fix src/ scripts/ tests/

typecheck:
	uv run mypy src/

# ─── Tests ───────────────────────────────────────────────────────────────────
test:
	uv run pytest tests/ -v --cov=citicompli --cov-report=term-missing

test-retrieval:
	uv run pytest tests/test_retrieval.py -v

test-auth:
	uv run pytest tests/test_auth.py -v

# ─── Database ────────────────────────────────────────────────────────────────
db-shell:
	docker exec -it citicompli_postgres psql -U citicompli -d citicompli

neo4j-shell:
	docker exec -it citicompli_neo4j cypher-shell -u neo4j -p citicompli_dev

# ─── Quick health check ───────────────────────────────────────────────────────
health:
	curl -s http://localhost:8000/health/ready | python3 -m json.tool

# ─── Cleanup ─────────────────────────────────────────────────────────────────
clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
	rm -rf .coverage htmlcov/ .pytest_cache/ .ruff_cache/ .mypy_cache/

# ─── Graph (Week 2) ───────────────────────────────────────────────────────────
graph-init:
	uv run python scripts/init_graph.py

graph-seed:
	uv run python scripts/seed_graph.py

graph-browser:
	@echo "Neo4j Browser → http://localhost:7474"
	@echo "Login: neo4j / citicompli_dev"
	@echo ""
	@echo "Demo query (full impact chain):"
	@echo "MATCH path = (r:Regulation {id:'FED-2025-CAP-047'})-[*..4]->(t:Team)"
	@echo "RETURN path"
