# Contributing and coding rules

These rules apply to all code, tests and documents in this repository.

## Architecture

The code has four layers. A layer imports only from the layers below it.

| Layer | Package | Contents | Can import |
|---|---|---|---|
| Domain | `domain/` | rules, selection file rules, image metrics. No I/O | stdlib, numpy, OpenCV |
| Application | `application/` | use cases and ports (interfaces) | domain |
| Adapters | `adapters/`, `web/` | ffmpeg, files, jobs, FastAPI | application, domain |
| Plugins | `plugins/<name>/` | optional integrations | all layers |

- `container.py` is the only place that builds the objects and connects them.
- A use case gets its adapters as ports (`application/ports.py`). It does not create them.
- A plugin connects through the `Plugin` protocol (`plugins/__init__.py`): catalogs, selection file
  locations, job kinds, routes, pages. The core does not import a plugin.
- The core does not depend on a private or project package. A plugin that needs one calls its
  command-line tool.

## Code

- One function does one thing. Keep functions short. Split a function that needs a comment
  between its parts.
- One place for each fact: a constant, a schema, a rule. Do not copy it.
- Names tell the function: `selections_sha`, `frame_times`, `ExtractionError`. No abbreviations
  except common ones (`vid`, `cfg`, `idx`).
- Python: `snake_case` functions and variables, `PascalCase` classes, `UPPER_SNAKE` constants.
- Type hints on all public functions. Use `from __future__ import annotations`.
- No dead code, no commented-out code, no unused parameters.
- No host path, user name, customer name or project value in the code. Values come from the
  config.
- Fail with a clear message. Never guess a value. Each module raises its own error class
  (`SelectionError`, `ExtractionError`, ...). The web layer converts it to an HTTP status.
- Keyword-only arguments (`*`) for a constructor with more than four ports.
- Write files atomically (`adapters.files.write_atomic`).

## Comments and docstrings

- Language: ASD-STE100 Simplified Technical English. Short sentences, active voice, one
  instruction or fact per sentence.
- Tell what the code does: inputs, outputs, refusals, units. Do not tell when, why or how it was
  changed, and do not tell plans or history. Git records the history.
- Keep them short. A docstring has one line where one line is sufficient.
- A comment does not repeat the code. Write a comment only where the code alone does not show the
  function.
- Module docstring: the function of the module. Add a table of the formats or rules when the
  module implements them.

Examples:

```python
def frame_times(meta: dict) -> list[float]:
    """Source time of each frame: the packet times, or frame / fps when the counts disagree."""
```

Not: `"""New helper, added because the old times were wrong for VFR videos."""`

## Tests

- `tests/unit/`: domain and application logic, no subprocess, no files outside `tmp_path`.
- `tests/integration/`: the core app with a generated video. Skipped when ffmpeg is not found.
- `tests/plugins/`: plugin tests. A test that needs an external toolchain is skipped without it.
- A bug fix comes with a test that fails without the fix.
- A test name tells the expected behaviour: `test_status_follows_the_frame_fields_only`.

## Tooling

```bash
ruff check src tests            # lint, must pass
ruff format src tests           # format, line length 120
pytest -q                       # all tests
```

CI runs these commands on each push and pull request.

## Commits and pull requests

- Work on a branch. Merge by pull request.
- Commit subject: imperative, up to 72 characters, the function of the change
  (`Add rule sharp_colour_spread`). The body tells what changed and the checks that were done.
- One logical change per commit.
- The pull request lists the changes and the checks (lint, tests, manual test in the UI).
