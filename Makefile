.PHONY: up up-gns3 down down-volumes ps logs migrate seed test lint smoke

up:
	docker compose up --build -d

up-gns3:
	docker compose -f docker-compose.yml -f docker-compose.gns3.yml up --build -d --wait

down:
	docker compose down

down-volumes:
	@echo "WARNING: This deletes local PostgreSQL volume data (banking_pgdata)."
	docker compose down -v

ps:
	docker compose ps

logs:
	docker compose logs -f api postgres

migrate:
	docker compose exec api alembic upgrade head

seed:
	docker compose exec api python -m app.db.seed

test:
	docker compose run --rm api pytest

lint:
	docker compose run --rm api ruff check app tests

smoke:
	python scripts/smoke_test.py
