.PHONY: install lint type test cov serve demo docker
install:
	pip install -e ".[api,dev]"
lint:
	ruff check . && ruff format --check .
type:
	mypy
test:
	pytest
cov:
	pytest --cov=evalforge --cov-report=term-missing
serve:
	evalforge serve --reload
demo:
	evalforge grade examples/two_sum/solution.py examples/two_sum/tests.json
	-evalforge grade examples/hostile/infinite_loop.py examples/two_sum/tests.json
docker:
	docker compose up --build
