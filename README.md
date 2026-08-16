# Kdenlive BeatSync

A Kdenlive project processor that detects beats in audio clips and inserts them as timeline markers. Your original edit — video clips, effects, transitions, tracks, keyframes, FPS — is **never modified**. Only beat markers are added.

Built with [librosa](https://librosa.org/) for beat detection and native Kdenlive MLT XML for marker serialization.

## Features

- Beat detection via librosa (BPM estimation + beat tracking)
- Reads and writes native `.kdenlive` MLT XML — no intermediate formats
- Preserves all existing project elements (clips, effects, transitions, markers)
- Supports trimmed clips, speed-adjusted (timewarp) audio, multiple instances of the same source
- Interactive clip selection or batch mode
- Dry-run preview
- GUI and CLI interfaces
- 67 unit tests covering parsing, mapping, markers, and safe writing

## Install

```bash
pip install librosa numpy
```

## Quick Start

### GUI

```bash
python gui.py
```

1. Browse to your `.kdenlive` file
2. Select which audio clips to analyze
3. Click **Detect Beats & Sync**
4. Open the generated `_beats.kdenlive` in Kdenlive

### CLI

```bash
# Analyze all audio clips
python beatsync.py MyProject.kdenlive --all-audio

# Dry run (preview without writing)
python beatsync.py MyProject.kdenlive --all-audio --dry-run

# Force a specific BPM
python beatsync.py MyProject.kdenlive --all-audio --bpm 128

# Analyze specific clips by index
python beatsync.py MyProject.kdenlive --audio-index 1,3
```

## CLI Reference

```
python beatsync.py <input.kdenlive> [options]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--output` | `<name>_beats.kdenlive` | Output file path |
| `--all-audio` | off | Analyze all audio clips without prompting |
| `--audio-index` | — | Comma-separated 1-based indices (e.g. `1,3`) |
| `--interactive` | auto | Prompt for selection when multiple clips exist |
| `--bpm` | auto | Initial BPM hint for librosa |
| `--tightness` | `100` | Beat distribution tightness |
| `--offset` | `0:00:0` | Time offset (`HH:MM:SS`) added to all beats |
| `--marker-type` | `0` | Kdenlive marker category index (0–8) |
| `--dry-run` | off | Show what would happen without writing |
| `--force` | off | Overwrite output if it already exists |
| `--skip-missing` | off | Skip clips with missing source audio |

## Supported Audio Formats

WAV, MP3, FLAC, M4A, OGG, AAC

## How It Works

1. **Parse** — Reads the `.kdenlive` MLT XML, finds the sequence tractor, detects FPS
2. **Discover** — Walks all tracks to find audio clips with their source paths, trim points, speed factors, and timeline positions
3. **Analyze** — Runs librosa beat detection on each unique source file (cached)
4. **Map** — Converts source-space beat timestamps to timeline frames, accounting for in/out points, speed, and blank offsets
5. **Serialize** — Writes beat markers as JSON into `kdenlive:sequenceproperties.guides` on the sequence tractor
6. **Save** — Writes a new `.kdenlive` file; the original is never modified

## Marker Format

Beat markers appear on the Kdenlive timeline ruler as:

```json
{"pos": 150, "comment": "Beat 0", "type": 0, "duration": 0}
```

- `pos` — Frame position on the timeline
- `comment` — `"Beat 0"`, `"Beat 1"`, etc.
- `type` — Kdenlive marker category (color)
- `duration` — 0 (point marker)

## Project Structure

```
beatsync.py            # CLI entry point and orchestration
beat_detection.py      # Librosa beat detection wrapper
kdenlive_project.py    # MLT XML parsing and safe writing
kdenlive_markers.py    # Marker JSON generation, dedup, merge
timeline_map.py        # Source-to-timeline frame mapping
gui.py                 # tkinter GUI application
tests/
  fixtures/            # Minimal Kdenlive MLT v1.1 test fixtures
  test_beat_detection.py
  test_beatsync.py
  test_kdenlive_project.py
  test_markers.py
  test_timeline_map.py
```

## Running Tests

```bash
python -m unittest discover tests -v
```

## Requirements

- Python 3.9+
- [librosa](https://librosa.org/) — beat detection
- [numpy](https://numpy.org/) — numerical arrays
- [tkinter](https://docs.python.org/3/library/tkinter.html) — GUI (included with Python)

## License

[MIT](LICENSE)
