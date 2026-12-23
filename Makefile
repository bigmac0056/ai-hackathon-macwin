IMAGE ?= macwin:v5
PY ?= python3

.PHONY: install model serve bench check docker-build docker-run docker-bench test

install:
	$(PY) -m pip install -r requirements.txt

model:
	$(PY) scripts/model.py

serve: model
	bash scripts/serve.sh "$(PY)"

bench:
	$(PY) -m bench.run_bench --url http://127.0.0.1:8000 --csv data/check.csv --examples 3

check:
	$(PY) -m bench.run_bench --limit 5 --examples 1

test:
	$(PY) -m unittest discover -s tests

docker-build: model
	docker build -t $(IMAGE) .

docker-run:
	docker run --rm -p 127.0.0.1:8000:8000 --cpus=4 --memory=8g --memory-swap=8g $(IMAGE)

docker-bench: bench
