.PHONY: dev db api web seed test lint gen-api up down

db:            ## 開発用 DB を起動
	docker compose up -d db

api: db        ## API をホットリロードで起動（:8000）
	cd backend && uv run alembic upgrade head && uv run python -m app.seed.run && uv run uvicorn app.main:app --reload --port 8000

web:           ## 画面をホットリロードで起動（:5173、/api は :8000 へ）
	cd frontend && npm run dev

seed:          ## デモデータを作り直す
	cd backend && uv run python -m app.seed.run --reset

test:          ## すべてのテスト
	cd backend && uv run pytest -q
	cd frontend && npx vitest run

lint:          ## 静的検査
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run pyright
	cd frontend && npx oxlint src && npx tsc -b --noEmit

gen-api:       ## API の型を画面側に生成
	cd frontend && npm run gen:api

up:            ## 本番と同じ構成で起動（:8080）
	docker compose up -d --build

down:
	docker compose down
