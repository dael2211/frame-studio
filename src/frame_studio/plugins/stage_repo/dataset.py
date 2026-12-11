"""Dataset version from the accepted extractions of one or more videos: the files of the stage
repo for `dvc repro`.

Writes, in projects/<slug>/ of the stage repo:
  params.yaml        datasets.<name>-<version>: method manual, the accepted frame list, and the
                     selection record of each video (sections with rule, label, note; single
                     frames with note; review: excluded frames with reason; selection file sha256)
  dvc.yaml           data_preparation_<name>-<version> block, if the project has one block per
                     version; no change for a data_preparation foreach over datasets
  datasets/<name>/<version>/dataset.config.yaml

frame-studio does not emit a manifest. `dvc repro` runs extract, quality and emit.
The owner text (intended use, representativeness note, split rationale, test_sealed_by) comes
from the form. There is no default for it.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

from ... import __version__
from ...adapters.files import sha256
from ...application.library import Library
from ...application.selections import Selections
from ...domain import selection
from .repo import StageRepo

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^v\d+$")
OWNER_FIELDS = ("intended_use", "representativeness_note", "split_rationale", "test_sealed_by")


class DatasetError(ValueError):
    pass


def key_of(name: str, version: str) -> str:
    return f"{name}-{version}"


def urn(repo: StageRepo, name: str, version: str) -> str:
    return f"{repo.namespace()}:{repo.project}:dataset:{name}:{version}"


def registered(repo: StageRepo, name: str, version: str) -> bool:
    return repo.register.is_file() and urn(repo, name, version) in repo.register.read_text()


def _tool_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            check=True,
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=Path(__file__).parent, capture_output=True, text=True, check=True
        ).stdout.strip()
        return out.stdout.strip() + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def per_version_blocks(dvc: dict) -> bool:
    """True: one data_preparation_<key> block per version. False: a foreach over datasets."""
    stage = (dvc.get("stages") or {}).get("data_preparation") or {}
    return str(stage.get("foreach", "")).strip() != "${datasets}"


def _src_deps(dvc: dict) -> list[str]:
    """The code deps of an existing data_preparation_<key> block: one place for that list."""
    for name, stage in (dvc.get("stages") or {}).items():
        if name.startswith("data_preparation_") and "foreach" not in stage:
            return [d for d in stage.get("deps") or [] if str(d).startswith("../../src/")]
    return []


def gather(repo: StageRepo, library: Library, selections: Selections, vids: list[str]) -> list[dict]:
    """The accepted extraction of each video. Refuse a video outside a campaign or without a current acceptance."""
    if not vids:
        raise DatasetError("no video is selected")
    out = []
    for vid in sorted(set(vids)):
        video = library.get(vid)
        if not video.ref or "campaign" not in video.ref:
            raise DatasetError(f"{video.name} is not a file of a campaign. Ingest it as a campaign first")
        data = selections.load(video)
        state = selection.status(data)
        if state != "accepted":
            raise DatasetError(f"{video.name}: extraction is {state}. Extract, review and accept it first")
        path = selections.path(video)
        out.append(
            {
                "video": video,
                "ref": video.ref,
                "data": data,
                "path": path.relative_to(repo.project_dir).as_posix(),
                "sha256": sha256(path),
            }
        )
    return out


def check(repo: StageRepo, form: dict, bundle: list[dict]) -> dict:
    """Refuse a form that cannot give a dataset version. Return the facts."""
    name, version = str(form.get("name", "")).strip(), str(form.get("version", "")).strip()
    if not NAME_RE.match(name):
        raise DatasetError("name: use kebab-case, for example gent-scaffolds")
    if not VERSION_RE.match(version):
        raise DatasetError("version: use v1, v2, ...")
    for f in OWNER_FIELDS:
        if not str(form.get(f, "")).strip():
            raise DatasetError(f"{f} is empty. The owner writes this text")
    key = key_of(name, version)
    project = repo.project_dir
    params = yaml.safe_load((project / "params.yaml").read_text()) or {}
    if key in (params.get("datasets") or {}):
        raise DatasetError(f"params.yaml has datasets.{key}. A changed selection is a new version")
    dvc = yaml.safe_load((project / "dvc.yaml").read_text()) or {}
    if per_version_blocks(dvc) and f"data_preparation_{key}" in (dvc.get("stages") or {}):
        raise DatasetError(f"dvc.yaml has stage data_preparation_{key}")
    if (project / "datasets" / name / version).exists():
        raise DatasetError(f"datasets/{name}/{version} exists")
    campaigns = sorted({b["ref"]["campaign"] for b in bundle})
    missing = [c for c in campaigns if c not in (params.get("campaigns") or [])]
    if missing:
        raise DatasetError(f"campaigns {missing} are not in params.yaml campaigns (data_collection)")
    if not registered(repo, name, version):
        raise DatasetError(f"{urn(repo, name, version)} is not in the register. Allocate the ID first")
    try:
        fractions = {k: float(form.get(f"fraction_{k}", d)) for k, d in (("train", 1), ("val", 0), ("test", 0))}
    except ValueError:
        raise DatasetError("split fractions must be numbers") from None
    if abs(sum(fractions.values()) - 1.0) > 1e-6:
        raise DatasetError(f"split fractions {fractions} do not add up to 1")
    return {
        "name": name,
        "version": version,
        "key": key,
        "campaigns": campaigns,
        "fractions": fractions,
        "dvc": dvc,
        "params": params,
    }


def _record(b: dict) -> dict:
    """Selection record of one video, verbatim into extraction.params of the manifest."""
    r, data, ex = b["ref"], b["data"], b["data"]["extraction"]
    sels = []
    for x in data["selections"]:
        keep = (
            ("id", "kind", "start_frame", "end_frame", "label", "rule", "note")
            if x["kind"] == "section"
            else ("id", "kind", "frame_index", "note")
        )
        sels.append({k: x[k] for k in keep if k in x})
    return {
        "campaign": r["campaign"],
        "session": r["session_id"],
        "file_index": r["file_index"],
        "md5": b["video"].vid,
        "selections_file": {"path": b["path"], "sha256": b["sha256"]},
        "selections": sels,
        "review": {
            "run": ex["run"],
            "filters": ex["filters"],
            "accepted_by": ex["accepted_by"],
            "accepted_utc": ex["accepted_utc"],
            "counts": ex["counts"],
            "excluded": [{"frame_index": e["frame_index"], "reason": e["reason"]} for e in ex["excluded"]],
        },
    }


def _entry(form: dict, bundle: list[dict], facts: dict) -> dict:
    frames = sorted(
        {
            (b["ref"]["campaign"], b["ref"]["session_id"], b["ref"]["file_index"], f["frame_index"])
            for b in bundle
            for f in b["data"]["extraction"]["frames"]
        }
    )
    dedup = {
        "hamming_threshold": int(form.get("hamming_threshold", 6)),
        "far_pairs": int(form.get("far_pairs", 2000)),
        "seed": int(form.get("dedup_seed", 0)),
    }
    return {
        "dir": f"datasets/{facts['name']}/{facts['version']}",
        "extract": {
            "method": "manual",
            "frames": [{"campaign": c, "session": s, "file_index": fi, "frame_index": i} for c, s, fi, i in frames],
            "min_sharpness": 0.0,  # the review applied the filters (selection.videos[].review)
            "drop_dead": False,
            "image_format": "png",
        },
        "dedup": dedup,
        "split": {
            "rule": "by_recording_session_and_time",
            "fractions": facts["fractions"],
            "rationale": str(form["split_rationale"]).strip(),
        },
        "selection": {
            "tool": f"frame-studio {__version__} ({_tool_commit()})",
            "frame_index": "decode count",
            "videos": [_record(b) for b in bundle],
        },
    }


def _insert_params(text: str, key: str, entry: dict) -> str:
    block = yaml.safe_dump({key: entry}, sort_keys=False, default_flow_style=None, width=110, allow_unicode=True)
    block = "".join("  " + line if line.strip() else line for line in block.splitlines(True))
    lines = text.splitlines(True)
    start = next((i for i, line in enumerate(lines) if re.match(r"^datasets:\s*(\{\}\s*)?(#.*)?$", line)), None)
    if start is None:
        raise DatasetError("params.yaml has no top-level datasets: key")
    lines[start] = "datasets:\n"
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^[^\s#]", lines[i])), len(lines))
    while end - 1 > start and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
        end -= 1
    if end > 0 and not lines[end - 1].endswith("\n"):
        lines[end - 1] += "\n"
    return "".join([*lines[:end], block, *lines[end:]])


def _insert_dvc(text: str, key: str, facts: dict, deps: list[str]) -> str:
    d = f"datasets/{facts['name']}/{facts['version']}"
    lines = [
        f"  data_preparation_{key}:",
        "    # frame-studio: accepted frame list (method manual).",
        f"    cmd: frame-extraction extract --dataset {d}",
        "    deps:",
    ]
    lines += [f"      - {x}" for x in deps]
    lines += ["    params:", f"      - datasets.{key}", "    outs:", f"      - {d}/frames", "", ""]
    anchor = re.search(r"^  quality_measures:", text, re.M)
    if anchor is None:
        raise DatasetError("dvc.yaml has no quality_measures stage to insert before")
    return text[: anchor.start()] + "\n".join(lines) + text[anchor.start() :]


def _config(repo: StageRepo, form: dict, facts: dict, campaign_ids: list[str], created_by: dict) -> dict:
    d = f"datasets/{facts['name']}/{facts['version']}"
    notes = str(form.get("notes", "")).strip()
    auto = (
        "Frames from sections and single frames selected and reviewed in frame-studio. Method manual: the "
        "accepted frame list and the selection record (rules, notes, review) are in extraction.params. "
        "Frame numbers are decode counts."
    )
    return {
        "kind": "dataset",
        "project": repo.project,
        "name": facts["name"],
        "version": facts["version"],
        "intended_use": str(form["intended_use"]).strip(),
        "created_by": created_by,
        "produced_by": {"dvc_stage": "data_preparation", "pipeline_file": f"projects/{repo.project}/dvc.yaml"},
        "parents": campaign_ids,
        "outputs": [{"path": f"{d}/frames", "dvc_out": "dvc.lock"}, {"path": f"{d}/reports", "dvc_out": "dvc.lock"}],
        "environment": {"lockfile": "requirements.lock"},
        "notes": f"{notes} {auto}".strip(),
        "extraction": {
            "campaigns": [f"campaigns/{c}" for c in facts["campaigns"]],
            "params": facts["key"],
            "strata": "configs/strata.yaml",
        },
        "body": {
            "annotation": {"status": "not_yet_annotated"},
            "composition": {
                "quality_measures": {"representativeness_note": str(form["representativeness_note"]).strip()}
            },
            "splits": {"test_sealed_by": str(form["test_sealed_by"]).strip()},
        },
    }


def write(repo: StageRepo, bundle: list[dict], form: dict) -> dict:
    """Write params.yaml, dvc.yaml and dataset.config.yaml of the new version. Return the facts."""
    facts = check(repo, form, bundle)
    project = repo.project_dir
    entry = _entry(form, bundle, facts)
    selection_files = sorted(b["path"] for b in bundle)
    campaign_ids, created_by = [], None
    for c in facts["campaigns"]:
        src = yaml.safe_load((project / "campaigns" / c / "source.manifest.yaml").read_text())
        campaign_ids.append(src["id"])
        cb = (yaml.safe_load((project / "campaigns" / c / "source.config.yaml").read_text()) or {}).get("created_by")
        created_by = created_by or cb
    if not created_by:
        raise DatasetError("source.config.yaml of the campaigns has no created_by")
    deps = []
    for c in facts["campaigns"]:
        deps += [f"campaigns/{c}/raw", f"campaigns/{c}/source.manifest.yaml"]
    deps += [*selection_files, "configs/strata.yaml", f"{entry['dir']}/dataset.config.yaml", *_src_deps(facts["dvc"])]

    params_path, dvc_path = project / "params.yaml", project / "dvc.yaml"
    params_text, dvc_text = params_path.read_text(), dvc_path.read_text()
    new_params = _insert_params(params_text, facts["key"], entry)
    loaded = yaml.safe_load(new_params)
    if loaded["datasets"].get(facts["key"]) != entry or {k: v for k, v in loaded.items() if k != "datasets"} != {
        k: v for k, v in facts["params"].items() if k != "datasets"
    }:
        raise DatasetError("params.yaml insert check failed. No file is changed")
    blocks = per_version_blocks(facts["dvc"])
    stage = f"data_preparation_{facts['key']}" if blocks else f"data_preparation@{facts['key']}"
    new_dvc = _insert_dvc(dvc_text, facts["key"], facts, deps) if blocks else dvc_text
    if blocks and stage not in (yaml.safe_load(new_dvc).get("stages") or {}):
        raise DatasetError("dvc.yaml insert check failed. No file is changed")

    ddir = project / entry["dir"]
    ddir.mkdir(parents=True)
    config = _config(repo, form, facts, campaign_ids, created_by)
    (ddir / "dataset.config.yaml").write_text(
        f"# Written by frame-studio {__version__} from the accepted extractions of {len(bundle)} video(s).\n"
        + yaml.safe_dump(config, sort_keys=False, allow_unicode=True, width=100)
    )
    params_path.write_text(new_params)
    dvc_path.write_text(new_dvc)
    return {
        "key": facts["key"],
        "dir": entry["dir"],
        "urn": urn(repo, facts["name"], facts["version"]),
        "stage": stage,
        "frames": len(entry["extract"]["frames"]),
        "selection_files": selection_files,
        "records": entry["selection"]["videos"],
        "files": ["params.yaml", "dvc.yaml", f"{entry['dir']}/dataset.config.yaml"],
    }
