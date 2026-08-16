"""Kdenlive BeatSync CLI.

Takes a .kdenlive project, detects beats in its audio clips, and writes
a new .kdenlive project that preserves the original edit and adds timeline
beat markers.

The original .kdenlive file is NEVER modified.
"""
import argparse
import datetime
import os
import sys
import time

from beat_detection import detect_beats, parse_delta, SUPPORTED_FORMATS
from kdenlive_project import KdenliveProject, frames_to_timecode
from timeline_map import (
    discover_audio_clips,
    map_beats_to_timeline,
    merge_clips_by_source,
    seconds_to_timecode,
    seconds_to_frames,
)
from kdenlive_markers import (
    make_beat_markers,
    dedup_markers,
    merge_markers,
    validate_markers,
)


def default_output_path(input_path):
    """Generate '<name>_beats.kdenlive' sibling to input."""
    base = os.path.abspath(input_path)
    name, ext = os.path.splitext(base)
    return f"{name}_beats{ext or '.kdenlive'}"


def unique_output_path(path):
    """If `path` exists, append _1, _2, ... until a free name is found."""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    i = 1
    while True:
        candidate = f"{stem}_{i}{ext}"
        if not os.path.exists(candidate):
            return candidate
        i += 1


def fmt_duration(seconds):
    """Format a duration in seconds as MM:SS or HH:MM:SS."""
    s = int(seconds)
    m = s // 60
    s = s % 60
    if seconds >= 3600:
        h = seconds // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        return f"{int(h):d}:{int(m):02d}:{int(s):02d}"
    return f"{int(m):02d}:{int(s):02d}"


def parse_clip_selection(arg, total):
    """Parse a --audio-index argument like '1' or '1,3' or 'all'.

    Returns list of 1-based indices.
    """
    if arg is None:
        return list(range(1, total + 1))
    s = arg.strip().lower()
    if s in ("all", "*"):
        return list(range(1, total + 1))
    out = []
    for piece in s.split(","):
        piece = piece.strip()
        if not piece:
            continue
        n = int(piece)
        if n < 1 or n > total:
            raise ValueError(
                f"audio-index {n} out of range (1..{total})"
            )
        out.append(n)
    return sorted(set(out))


def select_clips_interactive(clips):
    """Ask user to choose clips (returns list of selected clip dicts)."""
    print("\nAudio clips found:")
    for i, c in enumerate(clips, start=1):
        path = c["source_path"] or "<unknown>"
        start = seconds_to_timecode(c["timeline_start_seconds"], c.get("fps", 25))
        dur = fmt_duration(c["timeline_duration_seconds"])
        exists = "ok" if c["source_exists"] else "MISSING"
        print(f"  [{i}] {os.path.basename(path)}  ({exists})")
        print(f"      source:    {path}")
        print(f"      timeline:  {start} -> {start} + {dur}")
        print(f"      source in: {c['source_in_frames']} fr, out: {c['source_out_frames']} fr")
    print()
    raw = input("Select clips to analyze (comma-separated, or 'all'): ").strip()
    return parse_clip_selection(raw, len(clips))


def print_project_summary(project):
    print(f"Project: {os.path.basename(project.path)}")
    print(f"  Format:    Kdenlive doc v{project.doc_version}")
    print(f"  FPS:       {project.fps:.4f} ({project.fps_num}/{project.fps_den})")
    print(f"  Guides property: {project.guides_property_name}")


def discover_project(project):
    clips = discover_audio_clips(project, project.path)
    print(f"\nAudio clips found: {len(clips)}")
    for i, c in enumerate(clips, start=1):
        path = c["source_path"] or "<unknown>"
        start = seconds_to_timecode(c["timeline_start_seconds"], project.fps)
        dur = fmt_duration(c["timeline_duration_seconds"])
        exists = "ok" if c["source_exists"] else "MISSING"
        print(f"  [{i}] {os.path.basename(path)}  ({exists})")
        print(f"      source:   {path}")
        print(f"      timeline: {start} -> {start} + {dur}")
    return clips


def get_clips_to_analyze(clips, args):
    """Apply CLI args to select which clips to analyze."""
    if not clips:
        return []
    if args.audio_index:
        indices = parse_clip_selection(args.audio_index, len(clips))
        return [clips[i - 1] for i in indices]
    if args.all_audio:
        return list(clips)
    if args.interactive or len(clips) > 1:
        if not sys.stdin.isatty():
            print("\nMultiple audio clips found but no --all-audio / --audio-index given; defaulting to all.")
            return list(clips)
        idxs = select_clips_interactive(clips)
        return [clips[i - 1] for i in idxs]
    # single clip
    return [clips[0]]


def analyze_and_build_markers(selected_clips, project, args, dry_run):
    """Detect beats, map to timeline, and apply to project as timeline guides."""
    offset = parse_delta(args.offset) if hasattr(args, "offset") and args.offset else datetime.timedelta()
    type_id = args.marker_type
    fps = project.fps

    # Cache beats per source so we don't re-analyze the same file
    beats_cache = {}
    
    total_added = 0
    total_preserved = 0

    existing = [] if dry_run else project.get_existing_guides()
    new_markers_global = []

    print()
    print("Mapping beats to timeline guides...")
    for clip in selected_clips:
        src = clip["source_path"]
        if not src:
            print(f"  Skipping clip {clip['entry_id']}: no source path")
            continue
        if not clip["source_exists"]:
            print(f"  ERROR: source not found: {src}")
            if not getattr(args, "skip_missing", False):
                raise FileNotFoundError(f"Audio source not found: {src}")
            continue

        if src in beats_cache:
            bpm_value, beat_seconds = beats_cache[src]
        else:
            print(f"  Analyzing: {os.path.basename(src)}")
            t0 = time.time()
            try:
                bpm_value, beat_times, _ = detect_beats(
                    src, bpm=args.bpm, tightness=args.tightness
                )
            except Exception as e:
                print(f"    ERROR: failed to analyze: {e}")
                if not getattr(args, "skip_missing", False):
                    raise
                continue
            elapsed = time.time() - t0
            print(f"    BPM: {bpm_value:.2f}  Beats: {len(beat_times)}  ({elapsed:.1f}s)")
            beat_seconds = beat_times
            beats_cache[src] = (bpm_value, beat_seconds)

        tl_frames = map_beats_to_timeline(beat_seconds, clip, fps)
        print(f"    -> {len(tl_frames)} mapped markers for timeline at {seconds_to_timecode(clip['timeline_start_seconds'], fps)}")
        new_markers_global.extend(make_beat_markers(tl_frames, type_id=type_id))

    new_markers_global = dedup_markers(new_markers_global)
    final_global = merge_markers(existing, new_markers_global)
    total_preserved = len(existing)
    total_added = len(final_global) - total_preserved
    
    if not dry_run:
        project.set_guides(final_global)
        
    total_final = len(final_global)

    print(f"\nExisting markers preserved: {total_preserved}")
    print(f"New beat markers added:    {total_added}")
    print(f"Total markers in output:   {total_final}")

    return None


def run(args):
    in_path = os.path.abspath(args.input)
    if not os.path.isfile(in_path):
        print(f"ERROR: file not found: {in_path}")
        return 1

    try:
        project = KdenliveProject(in_path)
    except Exception as e:
        print(f"ERROR: failed to parse project: {e}")
        return 2

    print()
    print("Kdenlive BeatSync")
    print_project_summary(project)

    clips = discover_project(project)

    if not clips:
        print("\nNo audio clips found in project.")
        if args.dry_run:
            return 0
        return 3

    selected = get_clips_to_analyze(clips, args)
    if not selected:
        print("No clips selected.")
        return 0

    analyze_and_build_markers(selected, project, args, dry_run=args.dry_run)

    if args.dry_run:
        print("\nDry run -- no files written.")
        return 0

    # Determine output path
    if args.output:
        out_path = args.output
    else:
        out_path = default_output_path(in_path)

    # Refuse to overwrite input
    if os.path.realpath(out_path) == os.path.realpath(in_path):
        print(f"ERROR: output path equals input: {out_path}")
        return 4

    if os.path.exists(out_path):
        if args.force:
            print(f"--force: overwriting existing file {out_path}")
        else:
            print(f"ERROR: output file already exists: {out_path}")
            print(f"Pass --force to overwrite, or --output to pick a different name.")
            return 5
        out_path = unique_output_path(out_path) if not args.force else out_path
    else:
        out_path = unique_output_path(out_path) if args.force else out_path

    # Write the modified project XML
    project.write(out_path)
    print(f"\nSaved: {out_path}")
    print("\nOpen the generated project in Kdenlive 26.04+.")
    return 0


def build_parser():
    p = argparse.ArgumentParser(
        prog="beatsync",
        description="Detect beats in a Kdenlive project's audio clips and "
                    "write a new .kdenlive with timeline markers added.",
    )
    p.add_argument("input", help="Input .kdenlive project file")
    p.add_argument("--output", help="Output .kdenlive path (default: <input>_beats.kdenlive)")
    p.add_argument("--all-audio", action="store_true",
                   help="Analyze all audio clips in the project")
    p.add_argument("--audio-index", type=str,
                   help="Comma-separated 1-based indices of clips to analyze (e.g. '1,3')")
    p.add_argument("--interactive", action="store_true",
                   help="Prompt for clip selection when multiple audio clips exist")
    p.add_argument("--bpm", type=float, default=None,
                   help="Initial BPM hint for librosa (default: auto)")
    p.add_argument("--tightness", type=float, default=100,
                   help="Beat distribution tightness (default: 100)")
    p.add_argument("--offset", default="0:00:0",
                   help="Time offset HH:MM:SS to add to all beats (default: 0:00:0)")
    p.add_argument("--marker-type", type=int, default=0,
                   help="Kdenlive marker category index 0..8 (default: 0)")
    p.add_argument("--dry-run", action="store_true",
                   help="Show what would happen without writing any file")
    p.add_argument("--force", action="store_true",
                   help="Overwrite output if it already exists")
    p.add_argument("--skip-missing", action="store_true",
                   help="Skip clips whose source audio file is missing")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except KeyboardInterrupt:
        print("\nAborted.")
        return 130


if __name__ == "__main__":
    sys.exit(main())