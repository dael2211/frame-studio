"""Stage repo plugin, end to end on the fixture campaign of the stage repo package:

proxy, selections, extract, review, accept, dataset version, prepare, dvc repro, publish to local
remotes. The extracted frames must be the accepted frames. The manifest must hold the rules, the
notes and the review. Needs FRAME_STUDIO_TEST_TOOLCHAIN=<bin folder with dvc, aievidence, frame-extraction>.
"""

import csv
import os
import re
import subprocess
import time
from pathlib import Path

import pytest
import yaml

frame_extraction = pytest.importorskip("frame_extraction")
validate = pytest.importorskip("aievidence.validate")
from aievidence.hashing import load_yaml  # noqa: E402
from aievidence.index import Index, default_roots  # noqa: E402

FIXTURE_DIR = Path(frame_extraction.__file__).resolve().parents[2] / "tests"
SLUG = "fixture-cam"


def sh(cwd, *cmd, env=None):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, env=env, check=False)
    assert r.returncode == 0, f"{cmd}: {r.stdout}\n{r.stderr}"
    return r.stdout


@pytest.fixture(scope="module")
def toolchain() -> Path:
    value = os.environ.get("FRAME_STUDIO_TEST_TOOLCHAIN")
    if not value or not (Path(value) / "dvc").is_file():
        pytest.skip("set FRAME_STUDIO_TEST_TOOLCHAIN to the bin folder of the stage repo env")
    return Path(value)


@pytest.fixture(scope="module")
def studio(toolchain, tools, tmp_path_factory):
    if not (FIXTURE_DIR / "pipeline_fixture.py").is_file():
        pytest.skip(f"no {FIXTURE_DIR}/pipeline_fixture.py")
    root = tmp_path_factory.mktemp("e2e")
    env = {**os.environ, "PATH": f"{toolchain}:{os.environ['PATH']}"}
    repo = Path(
        sh(
            FIXTURE_DIR,
            toolchain / "python",
            "-c",
            f"from pipeline_fixture import build; from pathlib import Path; print(build(Path({str(root)!r})))",
            env=env,
        ).strip()
    )
    sh(repo, toolchain / "dvc", "repro", "-q", f"projects/{SLUG}/dvc.yaml", env=env)
    sh(repo, "git", "add", "-A", env=env)
    sh(repo, "git", "commit", "-q", "-m", "ingest and deck-seg v1", env=env)
    sh(root, "git", "init", "-q", "--bare", "origin.git")
    sh(repo, "git", "remote", "add", "origin", root / "origin.git")
    sh(repo, toolchain / "dvc", "remote", "add", "-d", "local", root / "dvcstore", env=env)
    sh(repo, "git", "commit", "-q", "-am", "dvc remote", env=env)
    sh(repo, toolchain / "dvc", "push", "-q", env=env)
    sh(repo, "git", "push", "-q", "-u", "origin", "main", env=env)

    cfg = root / "frame-studio.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "cache_dir": str(root / "cache"),
                "author": "Test Author",
                "labels": ["event"],
                "tools": tools,
                "plugins": {"stage_repo": {"repo": str(repo), "project": SLUG, "toolchain_bin": str(toolchain)}},
            }
        )
    )
    os.environ["FRAME_STUDIO_CONFIG"] = str(cfg)
    from fastapi.testclient import TestClient

    from frame_studio.web.app import create_app

    return TestClient(create_app(cfg)), repo


def wait(client, job):
    for _ in range(600):
        st = client.get(f"/api/jobs/{job['id']}").json()
        if st["state"] not in ("queued", "running"):
            log = (
                Path(os.environ["FRAME_STUDIO_CONFIG"]).parent / "cache" / "jobs" / job["id"] / "log.txt"
            ).read_text()
            assert st["state"] == "done", f"{st}\n{log}"
            return st
        time.sleep(0.5)
    raise AssertionError("job timeout")


def test_selections_to_published_dataset(studio):
    client, repo = studio
    project = repo / "projects" / SLUG
    videos = client.get("/api/videos").json()["videos"]
    video = next(v for v in videos if v["ref"] and v["ref"]["manifest_path"].endswith("s02.mkv"))
    vid, n = video["vid"], video["ref"]["n_frames"]

    proxy = wait(client, client.post(f"/api/videos/{vid}/proxy").json())["result"]
    assert proxy["n_frames"] == n and proxy["index_check"] == "ok"

    selections = [
        {
            "id": "s001",
            "kind": "section",
            "start_frame": 20,
            "end_frame": 120,
            "label": "event",
            "rule": {"method": "every_nth", "n": 25},
            "note": "section note",
        },
        {
            "id": "s002",
            "kind": "section",
            "start_frame": 150,
            "end_frame": 199,
            "rule": {"method": "sharpest_per_bin", "n": 2},
        },
        {"id": "f001", "kind": "frame", "frame_index": 220, "note": "single frame note"},
    ]
    r = client.put(f"/api/videos/{vid}/selections", json={"selections": selections})
    assert r.status_code == 200, r.text
    assert r.json()["counts"] == {"s001": 5, "s002": None, "f001": 1}
    bad = client.put(f"/api/videos/{vid}/selections", json={"selections": [{**selections[0], "label": "other"}]})
    assert bad.status_code == 400 and "label list" in bad.json()["detail"]

    run = wait(
        client,
        client.post(f"/api/videos/{vid}/extract", json={"filters": {"min_sharpness": 0, "drop_dead": False}}).json(),
    )
    sha = run["result"]["run"]
    data = client.get(f"/api/videos/{vid}/runs/{sha}").json()["run"]
    got = [f["frame_index"] for f in data["frames"]]
    assert [i for i in got if i <= 120] == [20, 45, 70, 95, 120]
    assert len([i for i in got if 150 <= i <= 199]) == 2 and 220 in got
    assert data["per_selection"] == {"s001": 5, "s002": 2, "f001": 1}

    r = client.post(f"/api/videos/{vid}/accept", json={"run": sha, "excluded": {"45": "motion blur"}})
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["status"] == "accepted" and r.json()["summary"]["accepted"] == 7
    want = sorted(i for i in got if i != 45)

    note_only = [{**selections[0], "note": "changed note"}, selections[1], selections[2]]
    assert client.put(f"/api/videos/{vid}/selections", json={"selections": note_only}).json()["status"] == "accepted"

    form = {
        "name": "deck-seg",
        "version": "v2",
        "intended_use": "Fixture frames from sections.",
        "representativeness_note": "One synthetic session. Nothing else is claimed.",
        "split_rationale": "Annotation pool. All frames in train.",
        "test_sealed_by": "not applicable: no test split",
    }
    r = client.post("/api/versions", json={"videos": [vid], "form": form})
    assert r.status_code == 200, r.text
    version = r.json()
    assert version["written"]["stage"] == "data_preparation@deck-seg-v2"  # template: foreach over datasets
    assert client.post("/api/versions/deck-seg-v2/prepare").status_code == 409, "criterion first"

    note = Path(version["note"])
    assert "single frame note" in note.read_text() and "changed note" in note.read_text()
    note.write_text(
        note.read_text().replace(
            "OWNER: write the criterion here before `dvc repro`.", "The dataset has the 7 accepted frames."
        )
    )
    wait(client, client.post("/api/versions/deck-seg-v2/prepare").json())
    assert sh(repo, "git", "branch", "--show-current").strip() == "data/deck-seg-v2"
    assert sh(repo, "git", "status", "--porcelain").strip() == ""

    wait(client, client.post("/api/versions/deck-seg-v2/repro").json())
    ds = project / "datasets" / "deck-seg" / "v2"
    manifest = ds / "dataset.manifest.yaml"
    rep = validate.validate(
        load_yaml(manifest),
        path=str(manifest),
        repo_root=repo,
        manifest_path=manifest,
        index=Index(default_roots(project)),
        register_dir=project / "evidence-cache" / "register",
    )
    assert rep.ok, rep.render()
    with open(ds / "frames" / "frames.csv") as fh:
        rows = list(csv.DictReader(fh))
    assert sorted(int(r["frame_index"]) for r in rows) == want
    m = load_yaml(manifest)
    assert m["extraction"]["method"] == "manual"
    rec = m["extraction"]["params"]["selection"]["videos"][0]
    assert rec["review"]["excluded"] == [{"frame_index": 45, "reason": "motion blur"}]
    assert {s["id"]: s.get("note") for s in rec["selections"]} == {
        "s001": "changed note",
        "s002": None,
        "f001": "single frame note",
    }
    assert rec["selections"][0]["rule"] == {"method": "every_nth", "n": 25}
    assert rec["selections_file"]["path"].endswith(".selections.yaml")

    wait(client, client.post("/api/versions/deck-seg-v2/publish").json())
    assert sh(repo, "git", "status", "--porcelain").strip() == ""
    log = sh(repo, "git", "log", "-1", "--format=%B")
    trailers = subprocess.run(
        ["git", "interpret-trailers", "--parse"], input=log, capture_output=True, text=True, check=True
    ).stdout
    assert re.search(r"^Evidence-Id: urn:[a-z0-9-]+:fixture-cam:dataset:deck-seg:v2$", trailers, re.M)
    assert "Knowledge-Id:" in trailers
    assert "fixture-cam/dataset/deck-seg/v2" in sh(repo, "git", "ls-remote", "--tags", "origin")
