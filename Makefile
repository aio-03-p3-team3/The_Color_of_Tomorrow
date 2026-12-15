.DEFAULT_GOAL := help

COMPOSE_PROJECT ?= app-dev
ENV_FILE ?= .env
COMPOSE_FILES := -f compose.yaml -f compose.dev.yaml
COMPOSE := docker compose -p $(COMPOSE_PROJECT) --env-file $(ENV_FILE) $(COMPOSE_FILES)
STORYBOOK_PID_FILE ?= /tmp/$(COMPOSE_PROJECT)-storybook.pid
STORYBOOK_LOG_FILE ?= /tmp/$(COMPOSE_PROJECT)-storybook.log

.PHONY: help install install-frontend install-backend \
	dev-up storybook ensure-storybook-deps dev-build dev-down dev-logs dev-ps dev-config db-upgrade \
	lint lint-frontend lint-backend lint-fix lint-fix-frontend lint-fix-backend \
	format format-frontend format-backend format-check format-check-frontend format-check-backend \
	typecheck typecheck-frontend test test-frontend test-backend check

help: ## Show available commands
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "%-24s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: install-frontend install-backend ## Install frontend and backend development dependencies

install-frontend: ## Install frontend dependencies from the lockfile
	npm ci --prefix frontend

install-backend: ## Install backend dependencies, including development tools
	uv sync --project backend

dev-up: db-upgrade ensure-storybook-deps ## Build and start the local Compose development stack
	$(COMPOSE) up --build --detach --wait
	@if [ -f "$(STORYBOOK_PID_FILE)" ] && kill -0 "$$(cat "$(STORYBOOK_PID_FILE)")" 2>/dev/null; then \
		echo "Storybook is already running (http://127.0.0.1:6006)"; \
	else \
		rm -f "$(STORYBOOK_PID_FILE)"; \
		npm run storybook --prefix frontend >"$(STORYBOOK_LOG_FILE)" 2>&1 & \
		echo $$! >"$(STORYBOOK_PID_FILE)"; \
		sleep 2; \
		if ! kill -0 "$$(cat "$(STORYBOOK_PID_FILE)")" 2>/dev/null; then \
			cat "$(STORYBOOK_LOG_FILE)"; rm -f "$(STORYBOOK_PID_FILE)"; exit 1; \
		fi; \
		echo "Storybook started at http://127.0.0.1:6006 (log: $(STORYBOOK_LOG_FILE))"; \
	fi

storybook: ensure-storybook-deps ## Run the local Storybook development server
	npm run storybook --prefix frontend

ensure-storybook-deps: ## Install frontend dependencies when Storybook is unavailable
	@if [ ! -x frontend/node_modules/.bin/storybook ]; then npm ci --prefix frontend; fi

db-upgrade: ## Apply database migrations once before starting the API
	$(COMPOSE) up --detach --wait db
	$(COMPOSE) run --build --rm --no-deps api uv run --no-sync alembic upgrade head

dev-build: ## Build local Compose development images
	$(COMPOSE) build

dev-down: ## Stop and remove local Compose development containers
	@if [ -f "$(STORYBOOK_PID_FILE)" ]; then \
		storybook_pid="$$(cat "$(STORYBOOK_PID_FILE)")"; \
		if kill -0 "$$storybook_pid" 2>/dev/null; then kill "$$storybook_pid"; fi; \
		rm -f "$(STORYBOOK_PID_FILE)"; \
	fi
	$(COMPOSE) down

dev-logs: ## Follow logs from local Compose development services
	$(COMPOSE) logs --follow

dev-ps: ## Show local Compose development service status
	$(COMPOSE) ps

dev-config: ## Validate the merged local Compose configuration
	$(COMPOSE) config --quiet

lint: lint-frontend lint-backend ## Run frontend and backend linters

lint-frontend: ## Run Biome lint checks
	npm run lint --prefix frontend

lint-backend: ## Run Ruff lint checks
	uv run --project backend ruff check

lint-fix: lint-fix-frontend lint-fix-backend ## Apply frontend and backend lint fixes

lint-fix-frontend: ## Apply safe Biome lint fixes
	npm run lint:fix --prefix frontend

lint-fix-backend: ## Apply safe Ruff lint fixes
	uv run --project backend ruff check --fix

format: format-frontend format-backend ## Format frontend and backend files

format-frontend: ## Format frontend files with Biome
	npm run format --prefix frontend

format-backend: ## Format backend files with Ruff
	uv run --project backend ruff format

format-check: format-check-frontend format-check-backend ## Check frontend and backend formatting

format-check-frontend: ## Check frontend formatting with Biome
	npm run format:check --prefix frontend

format-check-backend: ## Check backend formatting with Ruff
	uv run --project backend ruff format --check

typecheck: typecheck-frontend ## Run frontend TypeScript checks

typecheck-frontend: ## Typecheck frontend files
	npm run typecheck --prefix frontend

test: test-frontend test-backend ## Run available automated tests

test-frontend: ## Run frontend Vitest tests once
	npm test --prefix frontend

test-backend: ## Run backend API and OpenAPI contract tests
	uv run --project backend pytest backend/tests

check: lint format-check typecheck test ## Run lint, formatting, type, and test checks
