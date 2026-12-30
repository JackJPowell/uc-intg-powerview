# Hunter Douglas Powerview integration for Unfolded Circle Remotes Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## v1.2.1

- Expose battery sensors for battery-powered shades whose hubs report battery data.
- Use `ExternalClientDevice` for connection events, watchdog recovery, and reconnection;
  refresh cached hub data every 30 seconds and close client HTTP sessions on disconnect.

- Adopt the shared ARM64 Python 3.14 build and release workflow.
- Consolidate development tools, add shared Ruff, ty, and pytest defaults, and fix application type annotations.
- Replace mypy with ty and use shared build workflow `v1.0.1`.

---

## v0.1.0 - 2025-09-23
### Added
- First version.
