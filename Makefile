.PHONY: help venv install activate venv-guard lint lint-tests format format-tests
SOURCES := apps coded_tools middleware neuro_san_studio
TESTS   := tests
.DEFAULT_GOAL := help

RUFF_FORMAT_CHECK := --check --diff
RUFF_LINT_CHECK := --output-format=full
RUFF_IMPORTS_FIX := --select I --fix

venv: # Set up a virtual environment in project
	@if [ ! -d "venv" ]; then \
		echo "Creating virtual environment in ./venv..."; \
		python3 -m venv venv; \
		echo "Virtual environment created."; \
	else \
		echo "Virtual environment already exists."; \
	fi

venv-guard: 
	@if [ -z "$$VIRTUAL_ENV" ] && [ -z "$$CONDA_DEFAULT_ENV" ] && \
	  ! (pipenv --venv >/dev/null 2>&1) && ! (uv venv list >/dev/null 2>&1); then \
		echo ""; \
		echo "Error: This task must be run inside an active Python virtual environment."; \
		echo "Detected: no venv, virtualenv, Poetry, Pipenv, Conda, or uv environment."; \
		echo "Please activate one of the supported environments before continuing."; \
		echo ""; \
		echo "Examples:"; \
		echo "  venv:       source venv/bin/activate"; \
		echo "  Poetry:     poetry shell"; \
		echo "  Pipenv:     pipenv shell"; \
		echo "  Conda:      conda activate <env_name>"; \
		echo "  uv:         source .venv/bin/activate"; \
		echo ""; \
		exit 1; \
	fi

install: venv ## Install all dependencies in the virtual environment
	@echo "Installing all dependencies including test dependencies in virtual environment..."
	@. venv/bin/activate && pip install --upgrade pip
	@. venv/bin/activate && pip install -r requirements.txt -r requirements-build.txt
	@echo "All dependencies including test dependencies installed successfully."

activate: ## Activate the venv
	@if [ ! -d "venv" ]; then \
		echo "No virtual environment detected..."; \
		echo "To create a virtual environment and install dependencies, run:"; \
		echo "    make install"; \
		echo ""; \
	else \
		echo "To activate the environment in your current shell, run:"; \
		echo "    source venv/bin/activate"; \
		echo ""; \
	fi

format-source: venv-guard
	# Apply format and import sorting via ruff
	ruff check $(RUFF_IMPORTS_FIX) $(SOURCES)
	ruff format $(SOURCES)

format-tests: venv-guard
	# Apply format and import sorting via ruff
	ruff check $(RUFF_IMPORTS_FIX) $(TESTS)
	ruff format $(TESTS)

format: format-source format-tests

lint-check-source: venv-guard
	# Run format and lint checks via ruff, then pylint
	ruff format $(SOURCES) $(RUFF_FORMAT_CHECK)
	ruff check $(SOURCES) $(RUFF_LINT_CHECK)
	pylint $(SOURCES)/
	pymarkdown --config ./.pymarkdownlint.yaml scan ./docs ./README.md

lint-check-tests: venv-guard
	# Run format and lint checks via ruff, then pylint
	ruff format $(TESTS) $(RUFF_FORMAT_CHECK)
	ruff check $(TESTS) $(RUFF_LINT_CHECK)
	pylint $(TESTS)

lint-check: lint-check-source lint-check-tests

lint: format lint-check

test-unit: venv-guard ## Run unit tests with coverage, without lint
	python -m pytest tests/ --verbose --cov=coded_tools --cov=neuro_san_studio -m "not integration and not smoke"

test-smoke: venv-guard ## Run the packaged-install smoke tests (builds a wheel, installs it)
	python -m pytest tests/ --verbose -m "smoke"

# The Agent Network Designer and the networks it calls.
DESIGNER_NETWORKS := agent_network_designer agent_network_editor agent_network_instructions_editor \
	agent_network_query_generator tools/internet_info_gatherer

# ns validate exits 0 when it skips the class check, so each run must also print the class check's own verdict.
validate-designer-networks: venv-guard ## Validate the designer networks and load their coded tool and middleware classes
	@for network in $(DESIGNER_NETWORKS); do \
		echo "Validating registries/$$network.hocon"; \
		output=$$(python -m neuro_san_studio validate registries/$$network.hocon 2>&1); status=$$?; \
		echo "$$output"; \
		if [ $$status -ne 0 ] || ! echo "$$output" | grep --quiet "Class check passed"; then \
			echo "Validation failed for registries/$$network.hocon"; \
			exit 1; \
		fi; \
	done

test: lint test-unit ## Run lint, then tests with coverage

test-integration: install
	@. venv/bin/activate && \
	export PYTHONPATH=`pwd` && \
	export AGENT_TOOL_PATH=coded_tools/:neuro_san_studio.coded_tools:neuro_san_studio.agent_network_designer.tools && \
	export AGENT_MANIFEST_FILE=registries/manifest.hocon && \
	pytest -s -m "integration" --durations=100

# Test the Agent Network Designer (AND)
test-designer: install
	@. venv/bin/activate && \
	cleanup() { \
		if [ -f server.pid ]; then \
			kill "$$(cat server.pid)" 2>/dev/null || true; \
			rm -f server.pid; \
		fi; \
	}; \
	trap cleanup EXIT; \
	echo "# Start the neuro-san server" && \
	export NEURO_SAN_SERVER_HTTP_PORT=8080 && ./build_scripts/server_start.sh && \
	echo "# Run the Agent Network Designer integration tests" && \
	export PYTHONPATH=`pwd` && \
	export AGENT_TOOL_PATH=coded_tools/:neuro_san_studio.coded_tools:neuro_san_studio.agent_network_designer.tools && \
	export AGENT_MANIFEST_FILE=registries/manifest.hocon && \
	pytest --capture=no --verbose -m "integration_agent_network_designer" --durations=100

help: ## Show this help message and exit
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[m %s\n", $$1, $$2}'
