COMPOSE ?= docker compose
# Chạy lệnh backend qua `run --rm` để không cần service api đang sống.
BACKEND ?= $(COMPOSE) run --rm --no-deps api
TEST_DB_URL ?= postgresql+psycopg://postgres:postgres@postgres:5432/cinema_booking_test

.PHONY: help up down logs api-logs build ps lint format typecheck test test-postgres coverage \
        migration migrate downgrade seed reseed create-admin create-test-db shell smoke api-test

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

up:  ## Dựng toàn bộ stack (postgres, redis, api, nginx, mailhog); api tự migrate + seed
	$(COMPOSE) up -d --wait

down:  ## Dừng và xoá container (giữ dữ liệu)
	$(COMPOSE) down

logs:  ## Xem log tất cả service
	$(COMPOSE) logs -f

api-logs:  ## Xem log API (mỗi request một dòng, kèm request_id)
	$(COMPOSE) logs -f api

build:  ## Build lại image backend
	$(COMPOSE) build api

ps:  ## Trạng thái service
	$(COMPOSE) ps

lint:  ## ruff check + ruff format --check
	$(BACKEND) sh -c "ruff check . && ruff format --check ."

format:  ## Tự sửa lint và format
	$(BACKEND) sh -c "ruff check --fix . && ruff format ."

typecheck:  ## mypy
	$(BACKEND) mypy app

test:  ## Chạy unit + integration test trên SQLite in-memory
	$(BACKEND) pytest

create-test-db:  ## Tạo database cho test trên Postgres nếu chưa có
	$(COMPOSE) up -d --wait postgres
	$(COMPOSE) exec -T postgres sh -c "psql -U postgres -tc \"SELECT 1 FROM pg_database WHERE datname='cinema_booking_test'\" | grep -q 1 || psql -U postgres -c 'CREATE DATABASE cinema_booking_test'"

test-postgres: create-test-db  ## Chạy cùng bộ test trên Postgres thật (qua migration)
	$(COMPOSE) run --rm -e TEST_DATABASE_URL=$(TEST_DB_URL) api pytest

coverage:  ## Chạy test kèm coverage gate 80%
	$(BACKEND) pytest --cov=app --cov-report=term-missing --cov-fail-under=80

migration:  ## Sinh migration mới: make migration m="mo ta"
	$(BACKEND) python -m alembic revision --autogenerate -m "$(m)"

migrate:  ## Áp migration lên head
	$(BACKEND) python -m alembic upgrade head

downgrade:  ## Hạ một bước migration
	$(BACKEND) python -m alembic downgrade -1

seed:  ## Seed dữ liệu mẫu (bỏ qua bản ghi đã có)
	$(BACKEND) python scripts/seed.py

reseed:  ## Xoá dữ liệu rồi seed lại
	$(BACKEND) python scripts/seed.py --reset

create-admin:  ## Tạo admin: make create-admin email=boss@example.com name="Quản trị"
	$(COMPOSE) run --rm api python scripts/create_admin.py --email "$(email)" --name "$(name)"

shell:  ## Vào shell trong container backend
	$(BACKEND) bash

smoke:  ## Kiểm tra nhanh API qua Nginx
	curl -fsS http://localhost:$${HTTP_PORT:-8080}/health && echo "" && echo "OK"

api-test:  ## Chạy Postman collection qua Nginx (postman/ không commit, xem README)
	npx -y newman@6 run postman/CinemaBooking.postman_collection.json \
		--env-var baseUrl=http://localhost:$${HTTP_PORT:-8080}
