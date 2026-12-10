.PHONY: install demo live lint api web

install:
	python -m pip install -e .

demo:
	python -m football_kg.cli demo fixture --output outputs/demo

live:
	python -m football_kg.cli crawl wikipedia --limit 3 --resume

lint:
	python -m ruff check src

api:
	python -m football_kg.api

web:
	npm --prefix apps/web run dev
