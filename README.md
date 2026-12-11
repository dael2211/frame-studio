# frame-studio

[![CI](https://github.com/dael2211/frame-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/dael2211/frame-studio/actions/workflows/ci.yml)

A web UI to select, extract and review frames from videos for computer vision datasets.

- Frame-accurate player: play, pause, speed 0.1x to 4x, frame step, seek. The frame number is
  burned into each proxy frame.
- Selections per video: sections with an extraction rule, label and note; single frames with a note.
- Extraction rules: every n-th frame, time spacing, random, edges, sharpest per time bin, motion and
  scene gates, and **sharp + spread over time, brightness and colour** (Auto-select button).
- Review: exclude frames with a reason, then accept. The accepted frame list goes into a YAML file
  next to the video.
- Plugins: optional integrations. The `stage_repo` plugin writes dataset versions into a DVC stage
  repo (see [docs/plugins/stage-repo.md](docs/plugins/stage-repo.md)).

## Install

Needs Python 3.11 or later and ffmpeg (with ffprobe).

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp frame-studio.example.yaml frame-studio.yaml    # set cache_dir, author, folders
.venv/bin/frame-studio serve
```

ffmpeg and ffprobe: `tools` in the config, then `FRAME_STUDIO_FFMPEG` / `FRAME_STUDIO_FFPROBE`,
then `PATH`.

The server binds to a loopback address only. The UI has no login. On a remote host, use an SSH
tunnel:

```bash
ssh -L 8765:localhost:8765 <host>        # then open http://localhost:8765
```

## Workflow

1. **Videos**: the library lists each video of the configured folders. A video is identified by
   the md5 of its bytes, not by its file name.
2. **Player**: "Build proxy" writes a browser proxy with one frame for each decoded source frame.
3. **Select**: add sections (start and end frame, rule, label, note) or single frames (key P).
   "Auto-select" adds one section over the whole video with rule `sharp_colour_spread`.
   Each change is saved at once.
4. **Extract → review**: a job decodes the source and applies the rules and filters. The review
   shows the frames per selection. Exclude a frame with a reason, then "Accept extraction".

A change of a frame range or a rule after the acceptance sets the status to `stale`. A change of a
note or a label keeps the acceptance.

## Frame numbers

A frame number is a decode count: frame i is the i-th frame that ffmpeg decodes from the source
(`-fps_mode passthrough`). Proxy frame i has the time i / fps, so the player gets the frame number
from the time. Times in the selection file are the source presentation times.

## Extraction rules

| Rule | Parameters | Frames |
|---|---|---|
| `all` | – | every frame of the section |
| `every_nth` | `n` | every n-th frame from the start frame |
| `every_seconds` | `seconds` | one frame each t seconds of source time |
| `count` | `n` | n frames, evenly spread over the section time |
| `random` | `n`, `seed` | n random frames |
| `random_spread` | `n`, `seed` | one random frame in each of n equal time bins |
| `edges` | `first_s`, `last_s`, `edge_nth`, `middle_nth` | more frames in the first and last seconds |
| `sharpest_per_bin` | `n` | the sharpest frame in each of n equal time bins |
| `motion_gated` | `motion_threshold`, `min_gap_frames` | a frame that moved from the last kept frame |
| `scene_change` | `scene_threshold`, `min_gap_frames` | a frame with a different colour histogram |
| `sharp_colour_spread` | `n`, `min_gap_s` | n sharp frames, spread over time, brightness and colour |

A random rule salts its seed with the video id and the selection id: the same input gives the same
frames. The last four rules decode the video at extraction.

`sharp_colour_spread`:

1. Exclude the keyframe and the next 2 frames of each GOP, frames with visible block edges
   (8 px grid gradient above the rolling median + 0.4), frames after a time gap, dark frames,
   and the first and last 2 s of the video.
2. Divide the section into n equal time bins. The candidates of a bin are its sharpest 25 %.
3. Bin 1 takes its sharpest candidate. Each next bin takes the candidate with the largest distance
   to the frames already selected, in the plane of z-scored brightness and redness (red / green).
   The minimum gap between two selected frames is `min_gap_s`.

Filters at extraction: `min_sharpness` (variance of the Laplacian) and `drop_dead` (lit share
below 0.02). A filtered frame starts as excluded in the review. A run with more than 5000 frames
is refused.

## Selection file

`<video file>.selections.yaml`, next to the video. A plugin can set another location.

```yaml
schema: frame-studio/selections/2
video: {md5, name}
selections:
  - {id: s001, kind: section, start_frame, end_frame, start_s, end_s, label, rule: {method, ...}, note, author, created_utc}
  - {id: f001, kind: frame, frame_index, t_s, note, author, created_utc}
extraction:            # written by "Accept extraction"
  run, selections_sha256, filters, accepted_by, accepted_utc,
  counts: {candidates, accepted, excluded}
  frames: [{frame_index, selections, sharpness}]
  excluded: [{frame_index, selections, sharpness, reason}]
```

`selections_sha256` hashes the frame fields only (id, kind, frames, rule), not notes and labels.

## Configuration

See [frame-studio.example.yaml](frame-studio.example.yaml).

| Key | Function |
|---|---|
| `cache_dir` | proxies, extraction runs, jobs, md5 cache |
| `author` | author of selections and acceptances |
| `folders` | folders with videos |
| `labels` | closed list of section labels. Empty: free text |
| `host`, `port` | server address. Loopback only |
| `tools` | `ffmpeg`, `ffprobe`, `font` |
| `plugins` | optional integrations, by name |

## Development

```bash
.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests
.venv/bin/pytest -q
```

Architecture: [docs/architecture.md](docs/architecture.md). Coding rules:
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
