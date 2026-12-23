.PHONY: setup pdfs ingest api ui test lint eval eval-offline up down

setup:
	uv sync --python 3.12 --all-extras

pdfs:
	uv run python scripts/make_sample_pdfs.py

ingest:
	uv run python scripts/ingest.py

api:
	uv run uvicorn app.main:app --reload --port 8000

ui:
	uv run streamlit run ui/streamlit_app.py --server.port 8501

test:
	uv run pytest -q

lint:
	uv run ruff check app scripts tests ui

eval:
	uv run python scripts/evaluate.py

eval-offline:
	uv run python scripts/evaluate.py --offline --skip-ragas

up:
	docker-compose up -d --build

down:
	docker-compose down
