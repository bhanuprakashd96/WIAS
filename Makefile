.PHONY: install api web wigolo dev check browser-check clean

install:
	cd services/api && uv venv --allow-existing && uv pip install -r requirements.txt
	cd apps/web && npm install

api:
	cd services/api && uv run uvicorn app.main:app --reload --port 8000

web:
	cd apps/web && npm run dev

wigolo:
	ONNXRUNTIME_NODE_INSTALL_CUDA=skip npx -y wigolo@0.3.4 serve --port 3333

dev:
	@echo "Run in two terminals:  make api  |  make wigolo"
	@echo "Then open http://127.0.0.1:8000/docs"
	@echo "Or:  docker compose up --build"

check:
	cd services/api && uv run python -m compileall -q app
	@echo "backend syntax ok"

browser-check:
	cd services/api && uv run python -c "from app.runtime_readiness import readiness_report; import json; print(json.dumps(readiness_report(), indent=2))"

test:
	cd services/api && uv run pytest -q

test-cov:
	cd services/api && uv run pytest -q --cov=app --cov-report=term-missing

clean:
	rm -rf services/api/.venv
	rm -f data/wis.db data/wis.db-wal data/wis.db-shm
