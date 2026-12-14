.PHONY: install test test-fast demo doctor docker-build docker-demo clean

install:            ## cria .venv e instala o projeto
	python3 -m venv .venv
	.venv/bin/pip install -U pip
	.venv/bin/pip install -e ".[dev]"

test:               ## todos os testes (inclui renderização real)
	.venv/bin/python -m pytest -q

test-fast:          ## sem renderização
	.venv/bin/python -m pytest -q -m "not render"

demo:               ## roda as 5 demonstrações (sem LLM)
	.venv/bin/hme demo --storyboard

doctor:             ## verifica o ambiente
	.venv/bin/hme doctor

docker-build:
	docker compose build

docker-demo:
	docker compose run --rm hme demo --only funcao-minimo

clean:
	rm -rf output media .pytest_cache
