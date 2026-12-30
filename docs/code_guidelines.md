# Code Style

- Code line length: 120
- Use double quotes by default.
- Ruff, ty, and pytest configuration lives in `pyproject.toml`.

## Tooling

Install all code linting tools:

```shell
uv sync
```

### Verify

Run the existing checks locally:
```shell
uv run python -m pylint intg-powerview
uv run python -m flake8 intg-powerview --max-line-length 120 --count --show-source --statistics
uv run python -m isort intg-powerview/. --profile black --check --verbose
uv run python -m black intg-powerview --check --verbose --line-length 120
```

Linting integration in PyCharm/IntelliJ IDEA:
1. Install plugin [Pylint](https://plugins.jetbrains.com/plugin/11084-pylint)
2. Open Pylint window and run a scan: `Check Module` or `Check Current File`

### Format Code
```shell
uv run python -m black intg-powerview --line-length 120
```

PyCharm/IntelliJ IDEA integration:
1. Go to `Preferences or Settings -> Tools -> Black`
2. Configure:
- Python interpreter
- Use Black formatter: `On code reformat` & optionally `On save`
- Arguments: `--line-length 120`

### Sort Imports

```shell
uv run python -m isort intg-powerview/. --profile black
```

### Shared defaults

Ruff, ty, and pytest are configured in `pyproject.toml`, adapted to
`intg-powerview` and its module names. Build tools remain in the separate `build`
group; normal `uv sync` installs the development groups and legacy tools.

```shell
uv run ruff check intg-powerview
uv run ruff format --check intg-powerview
uv run ty check
uv run pytest
```

The test suite covers battery reporting and the hub connection lifecycle with mocked HTTP clients.
The shared build workflow (`v1.0.1`) automatically detects and runs Ruff lint,
Ruff formatting, ty, and pytest from the project configuration.
