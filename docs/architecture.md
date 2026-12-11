# Architecture

```
src/frame_studio/
  domain/          rules.py        extraction rules: parameters, checks, planned frames
                   selection.py    selection file: schema, checks, merge, status, acceptance
                   gates.py        decoded rules that read frames in order (motion, scene, sharpest per bin)
                   spread.py       rule sharp_colour_spread: signals, exclusions, selection
                   metrics.py      sharpness, lit share
                   video.py        Video
  application/     ports.py        interfaces: Decoder, ProxyStore, Catalog, Hasher, SelectionStore, RunStore
                   library.py      videos of the folders and the catalogs
                   selections.py   save the selections, accept a run
                   extraction.py   plan and run an extraction
  adapters/        ffmpeg.py       probe, decode, packet table, proxy
                   files.py        atomic writes, md5 cache, selection files, run records, JPEG frames
                   jobs.py         job queue: one process per job, state in files
                   runner.py       job process
  web/             app.py          pages, JSON API, files, job events (SSE); templates/, static/
  plugins/         __init__.py     Plugin protocol and registry
                   stage_repo/     campaign catalog and dataset versions in a DVC stage repo
  container.py     builds the services from the settings
  settings.py      frame-studio.yaml
  __main__.py      command line: frame-studio serve
```

## Dependencies

```
web, adapters, plugins  ──►  application  ──►  domain
          └──────────────────────────────────────┘
container.py connects the adapters to the ports.
```

The domain has no I/O. The use cases know the ports only. The adapters implement the ports.

## Flow of one video

1. `Library.scan` reads the catalogs (from plugins) and the folders. The md5 of the file is the id.
2. Job `proxy`: `FileProxyStore.build` writes the proxy and its facts (frame count, packet times).
3. `Selections.save` checks each selection against the proxy frame count and writes the file.
4. Job `extract`: `Extraction.run` decodes the source once, applies the rules and the filters,
   and writes the JPEG frames. Rule `sharp_colour_spread` needs a second pass for its frames.
5. `Selections.accept` writes the reviewed frame list into the selection file.

## Jobs

The web process starts each job as a subprocess (`python -m frame_studio.adapters.runner <dir>`).
The job state is in `<cache_dir>/jobs/<id>/`. The browser gets progress and log as server-sent
events. Job kinds that a plugin marks as exclusive do not run at the same time.

## Plugins

A plugin is a class with these members:

| Member | Function |
|---|---|
| `name`, `label`, `nav` | registry name, header text, page links |
| `catalogs()` | extra video sources, with a reference per video |
| `locators()` | selection file location for a video, or None |
| `job_handlers(services)` | job kinds and their functions |
| `router(services, templates)` | API routes and pages |
| `exclusive_jobs`, `template_dir`, `static_dir` | job lock, page templates, static files |

Register a plugin in `plugins.REGISTRY`. Enable it in the config under `plugins: {<name>: {...}}`.
