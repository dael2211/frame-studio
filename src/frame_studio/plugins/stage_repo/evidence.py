"""Evidence steps of a dataset version, as command plans for the job runner.

1. allocate the ID in the evidence repo; commit and push the register on a branch
2. write the configs and a draft decision note; the owner writes the criterion in the note
3. prepare: config commit on branch data/<name>-<version> (emit refuses a dirty tree)
4. repro: dvc repro emit_manifest@<key>
5. publish: output commit with Evidence-* and Knowledge-Id trailers, tag, dvc push, git push, publish-check
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

from .repo import StageRepo

PHASE = "3-data-preparation"
CRITERION_MARK = "OWNER: write the criterion"


class EvidenceError(RuntimeError):
    pass


def git(repo: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise EvidenceError(f"git {' '.join(args)}: {out.stderr.strip()}")
    return out.stdout.strip()


def allocate_cmd(repo: StageRepo, name: str, version: str) -> tuple[list[str], Path]:
    if repo.evidence_repo is None or not (repo.evidence_repo / "register").is_dir():
        raise EvidenceError("evidence_repo is not set or has no register/ folder")
    return (
        [
            repo.tool("aievidence"),
            "id",
            "allocate",
            "--project",
            repo.project,
            "--kind",
            "dataset",
            "--name",
            name,
            "--version",
            version,
        ],
        repo.evidence_repo,
    )


def decision_note(repo: StageRepo, written: dict, form: dict, author: str) -> Path:
    """Draft decision note with the facts of the version. The owner writes the criterion."""
    out = subprocess.run(
        [
            repo.tool("aievidence"),
            "note",
            "new",
            "--project",
            repo.project,
            "--root",
            str(repo.root),
            "--kind",
            "decision",
            "--phase",
            PHASE,
            "--title",
            f"frame selection for dataset {written['key']}",
            "--author",
            author,
            "--relates-to",
            written["urn"],
            "--tag",
            "frame-studio",
        ],
        capture_output=True,
        text=True,
        env=repo.env(),
        check=False,
    )
    if out.returncode != 0:
        raise EvidenceError(f"aievidence note new: {out.stderr.strip()}")
    path = Path(out.stdout.strip().splitlines()[-1])
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(_facts(written, form)))
    return path


def _facts(written: dict, form: dict) -> list[str]:
    lines = [
        "",
        "### Facts written by frame-studio",
        "",
        f"- Dataset: `{written['urn']}`, params key `datasets.{written['key']}`, stage `{written['stage']}`.",
        f"- Method: `manual`. Accepted frames: {written['frames']}, from {len(written['records'])} video(s).",
        f"- Intended use (owner): {form['intended_use'].strip()}",
    ]
    for rec in written["records"]:
        rv = rec["review"]
        lines += [
            "",
            f"#### {rec['campaign']} · {rec['session']} · file {rec['file_index']}",
            "",
            f"- Selection file `{rec['selections_file']['path']}`, sha256 `{rec['selections_file']['sha256'][:16]}`.",
            f"- Review: accepted {rv['counts']['accepted']} of {rv['counts']['candidates']} frames, "
            f"excluded {rv['counts']['excluded']}; by {rv['accepted_by']}, {rv['accepted_utc']}. "
            f"Filters: {yaml.safe_dump(rv['filters'], default_flow_style=True).strip()}.",
        ]
        lines += [_selection_line(sel) for sel in rec["selections"]]
    return [
        *lines,
        "",
        "### Acceptance criterion (owner, before the run)",
        "",
        f"{CRITERION_MARK} here before `dvc repro`.",
        "",
    ]


def _selection_line(sel: dict) -> str:
    if sel["kind"] == "section":
        what = (
            f"section {sel['start_frame']}-{sel['end_frame']}, rule "
            f"`{yaml.safe_dump(sel['rule'], default_flow_style=True).strip()}`"
        )
        if sel.get("label"):
            what += f", label {sel['label']}"
    else:
        what = f"single frame {sel['frame_index']}"
    return f"- {sel['id']}: {what}." + (f" Note: {sel['note']}" if sel.get("note") else "")


def note_id(path: Path) -> str:
    return str(yaml.safe_load(path.read_text().split("---")[1])["id"])


def criterion_written(path: Path) -> bool:
    return CRITERION_MARK not in path.read_text()


def _names(repo: StageRepo, written: dict) -> dict:
    proj = f"projects/{repo.project}"
    name, version = written["dir"].split("/")[1:3]
    return {
        "proj": proj,
        "name": name,
        "version": version,
        "branch": f"data/{name}-{version}",
        "tag": f"{repo.project}/dataset/{name}/{version}",
        "manifest": f"{proj}/{written['dir']}/dataset.manifest.yaml",
    }


def _index_step(repo: StageRepo) -> dict:
    """The knowledge index, as the knowledge-page hook writes it."""
    return {
        "title": "note index",
        "cwd": repo.root,
        "cmd": [
            repo.tool("aievidence"),
            "note",
            "index",
            "--project",
            repo.project,
            "--out",
            f"projects/{repo.project}/knowledge/INDEX.md",
        ],
    }


def prepare_plan(repo: StageRepo, written: dict, note: Path) -> list[dict]:
    """Branch and config commit."""
    n = _names(repo, written)
    proj = n["proj"]
    paths = [
        f"{proj}/params.yaml",
        f"{proj}/dvc.yaml",
        f"{proj}/{written['dir']}/dataset.config.yaml",
        f"{proj}/knowledge",
        f"{proj}/evidence-cache",
    ] + [f"{proj}/{m}" for m in written["selection_files"]]
    return [
        {
            "title": "branch",
            "cwd": repo.root,
            "cmd": ["sh", "-c", "git switch {b} 2>/dev/null || git switch -c {b}".format(b=n["branch"])],
        },
        _index_step(repo),
        {"title": "stage configs", "cwd": repo.root, "cmd": ["git", "add", "--", *paths]},
        {
            "title": "commit configs",
            "cwd": repo.root,
            "cmd": [
                "sh",
                "-c",
                'git diff --cached --quiet || git commit -m "$0" -m "$1"',
                f"feat({repo.project}): dataset {n['name']} {n['version']} configs (frame-studio)",
                f"Knowledge-Id: {note_id(note)}",
            ],
        },
    ]


def repro_plan(repo: StageRepo, written: dict) -> list[dict]:
    return [
        {
            "title": "dvc repro",
            "cwd": repo.project_dir,
            "cmd": [repo.tool("dvc"), "repro", f"emit_manifest@{written['key']}"],
        }
    ]


def publish_plan(repo: StageRepo, written: dict, note: Path) -> list[dict]:
    """Output commit with trailers, tag, dvc push, git push, publish-check."""
    n = _names(repo, written)
    ae = repo.tool("aievidence")
    paths = [f"{n['proj']}/dvc.lock", f"{n['proj']}/{written['dir']}", f"{n['proj']}/knowledge"]
    subject = f"feat({repo.project}): dataset {n['name']} {n['version']} (frame-studio selection)"
    return [
        _index_step(repo),
        {"title": "stage outputs", "cwd": repo.root, "cmd": ["git", "add", "--", *paths]},
        {
            "title": "commit outputs",
            "cwd": repo.root,
            "cmd": [
                "sh",
                "-c",
                f'git commit -m "{subject}" -m "$("{ae}" trailers {n["manifest"]})\nKnowledge-Id: {note_id(note)}"',
            ],
        },
        {"title": "tag", "cwd": repo.root, "cmd": ["git", "tag", n["tag"]]},
        {"title": "dvc push", "cwd": repo.project_dir, "cmd": [repo.tool("dvc"), "push"]},
        {"title": "git push", "cwd": repo.root, "cmd": ["git", "push", "-u", "origin", n["branch"], n["tag"]]},
        {
            "title": "publish check",
            "cwd": repo.project_dir,
            "cmd": [ae, "publish-check", "--project", repo.project, "--dvc"],
        },
    ]


def register_plan(repo: StageRepo, name: str, version: str) -> list[dict]:
    """Commit and push the register of the evidence repo on a branch."""
    branch = f"register/{repo.project}-{name}-{version}"
    root = repo.evidence_repo
    return [
        {"title": "branch", "cwd": root, "cmd": ["git", "switch", "-c", branch]},
        {"title": "stage register", "cwd": root, "cmd": ["git", "add", "--", f"register/{repo.project}.yaml"]},
        {
            "title": "commit",
            "cwd": root,
            "cmd": ["git", "commit", "-m", f"register({repo.project}): allocate dataset {name} {version}"],
        },
        {"title": "git push", "cwd": root, "cmd": ["git", "push", "-u", "origin", branch]},
    ]
