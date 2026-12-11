# Plugin stage_repo

Campaign videos and dataset versions in a DVC stage repo with an evidence chain (manifests with
IDs, hashes and git trailers).

## Requirements

- A stage repo checkout with `projects/<slug>/project.yaml`.
- `toolchain_bin` with the command-line tools `dvc`, `aievidence` and `frame-extraction`.
- For ID allocation: a checkout of the ID register (`evidence_repo`).

## Config

```yaml
plugins:
  stage_repo:
    repo: ~/stage-repo
    project: my-project
    toolchain_bin: ~/.venvs/stage/bin
    evidence_repo: ~/evidence       # optional, for ID allocation
    urn_namespace: ""               # optional. Default: the namespace of the project register
```

## Campaign videos

The catalog reads `campaigns/<c>/source.manifest.yaml` and the DVC directory listing of
`campaigns/<c>/raw.dvc`. A video is found by its md5 in that listing. The selection file of a
campaign video is `campaigns/<c>/selections/<file stem>.selections.yaml` in the stage repo. A
proxy frame count different from the manifest frame count blocks the selections.

## Dataset version

Page "Dataset version": select the videos with an accepted extraction and write the owner text
(intended use, representativeness note, split rationale, `test_sealed_by`). There is no default
for the owner text.

| Step | Function |
|---|---|
| allocate | `aievidence id allocate`; commit and push the register on branch `register/<slug>-<name>-<version>` |
| write | `params.yaml` entry (method `manual`, frame list, selection record), `dvc.yaml` block, `dataset.config.yaml`, draft decision note |
| prepare | branch `data/<name>-<version>`, config commit. Refused until the note has the acceptance criterion |
| repro | `dvc repro emit_manifest@<key>` |
| publish | output commit with `Evidence-*` and `Knowledge-Id` trailers, tag `<slug>/dataset/<name>/<version>`, `dvc push`, `git push`, `aievidence publish-check --dvc` |

The merge by pull request stays with the owner.

## Test

```bash
FRAME_STUDIO_TEST_TOOLCHAIN=<toolchain_bin> pytest -q tests/plugins
```

The end-to-end test builds the fixture stage repo of the `frame-extraction` package and runs all
steps with local remotes. It is skipped without the toolchain.
