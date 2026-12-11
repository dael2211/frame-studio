"""Core flow without plugins: scan, proxy, selections, plan, extract, review, accept."""

from __future__ import annotations

import yaml
from fastapi.testclient import TestClient
from tests.conftest import copy_video, wait_job

from frame_studio.web.app import create_app


def test_select_extract_and_accept(tools, sample_video, tmp_path, monkeypatch):
    video_path = copy_video(sample_video, tmp_path / "videos")
    cfg = tmp_path / "frame-studio.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "cache_dir": str(tmp_path / "cache"),
                "author": "Test Author",
                "folders": [str(video_path.parent)],
                "tools": tools,
            }
        )
    )
    monkeypatch.setenv("FRAME_STUDIO_CONFIG", str(cfg))
    client = TestClient(create_app(cfg))

    videos = client.get("/api/videos").json()["videos"]
    assert [v["origin"] for v in videos] == ["folder"]
    vid = videos[0]["vid"]
    assert client.put(f"/api/videos/{vid}/selections", json={"selections": []}).status_code == 409, "proxy first"

    proxy = wait_job(client, client.post(f"/api/videos/{vid}/proxy").json())["result"]
    assert proxy["n_frames"] == 250 and proxy["index_check"] == "not_checked" and len(proxy["source_pts"]) == 250

    selections = [
        {"id": "s001", "kind": "section", "start_frame": 0, "end_frame": 249, "rule": {"method": "every_nth", "n": 50}},
        {
            "id": "s002",
            "kind": "section",
            "start_frame": 0,
            "end_frame": 249,
            "rule": {"method": "sharp_colour_spread", "n": 3, "min_gap_s": 1},
        },
        {"id": "f001", "kind": "frame", "frame_index": 7, "note": "single frame"},
    ]
    r = client.put(f"/api/videos/{vid}/selections", json={"selections": selections})
    assert r.status_code == 200, r.text
    assert r.json()["counts"] == {"s001": 5, "s002": None, "f001": 1}
    assert video_path.with_name(video_path.name + ".selections.yaml").is_file()

    job = client.post(f"/api/videos/{vid}/extract", json={"filters": {"min_sharpness": 0, "drop_dead": False}}).json()
    sha = wait_job(client, job)["result"]["run"]
    run = client.get(f"/api/videos/{vid}/runs/{sha}").json()
    frames = run["run"]["frames"]
    assert run["current"] and not run["accepted_here"]
    assert run["run"]["per_selection"]["s001"] == 5 and run["run"]["per_selection"]["f001"] == 1
    spread = [f["frame_index"] for f in frames if "s002" in f["selections"]]
    assert 1 <= len(spread) <= 3
    assert all(f % 25 > 2 and 50 <= f < 200 for f in spread), "no GOP head, no frame in the first or last 2 s"
    assert client.get(f"/runs/{vid}/{sha}/thumbs/{frames[0]['file']}").status_code == 200

    r = client.post(f"/api/videos/{vid}/accept", json={"run": sha, "excluded": {"7": "test"}})
    assert r.status_code == 200, r.text
    summary = r.json()["summary"]
    assert summary["status"] == "accepted" and summary["accepted"] == len(frames) - 1
