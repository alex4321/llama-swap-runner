.PHONY: venv install test test-integration test-all smoke lint format run install-service uninstall-service clean

venv:
	uv venv

install: venv
	uv pip install -e ".[dev]"

test:
	uv run pytest -m "not integration and not network"

test-integration:
	uv run pytest -m integration

test-all:
	uv run pytest

smoke:
	bash scripts/smoke.sh

lint:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

format:
	uv run ruff format src tests scripts
	uv run ruff check --fix src tests scripts

run:
	uv run browser-runner run

install-service:
	mkdir -p "$(HOME)/.config/systemd/user"
	sed "s|@WORKDIR@|$(CURDIR)|g" packaging/browser-runner.service > "$(HOME)/.config/systemd/user/browser-runner.service"
	systemctl --user daemon-reload
	systemctl --user enable --now browser-runner.service

uninstall-service:
	-systemctl --user disable --now browser-runner.service
	rm -f "$(HOME)/.config/systemd/user/browser-runner.service"
	systemctl --user daemon-reload

clean:
	rm -rf .venv .pytest_cache .ruff_cache .mypy_cache dist build src/*.egg-info
