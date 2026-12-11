# CLAUDE.md

Follow [CONTRIBUTING.md](CONTRIBUTING.md): architecture layers, code rules, comment style
(ASD-STE100, short, the function only), tests and tooling. Read
[docs/architecture.md](docs/architecture.md) before a change.

Before a commit:

```bash
ruff check src tests && ruff format --check src tests && pytest -q
```
