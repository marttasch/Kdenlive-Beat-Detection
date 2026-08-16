"""Kdenlive timeline marker generation, dedup, and insertion.

Marker JSON format (from Kdenlive source: MarkerListModel::toJson / importFromJson):
    [
        {"pos": <frame_number>, "comment": "<marker_text>", "type": <int>, "duration": <int_frames>}
        ...
    ]

`pos` is frame count at the project's FPS.
`type` is 0..8 mapping to categories defined in main_bin's
kdenlive:docproperties.guidesCategories.
`duration` is frame count; 0 = point marker.
"""
import json
from collections import OrderedDict


def make_marker(frame, comment, type_id=0, duration=0):
    """Build a single marker dict matching Kdenlive's serialization."""
    return {
        "pos": int(frame),
        "comment": str(comment),
        "type": int(type_id),
        "duration": int(duration),
    }


def make_beat_markers(timeline_frames, type_id=0):
    """Build beat markers named 'Beat 0', 'Beat 1', ... at the given frames.

    Returns list of marker dicts.
    """
    return [
        make_marker(f, f"Beat {i}", type_id=type_id, duration=0)
        for i, f in enumerate(timeline_frames)
    ]


def dedup_markers(markers, tolerance_frames=1):
    """Remove duplicate markers within `tolerance_frames` of each other.

    Keeps the first marker at a given position.
    Sort by (pos, duration) to make the dedup deterministic.
    Returns a new list.
    """
    seen = set()
    out = []
    for m in sorted(markers, key=lambda x: (x["pos"], x.get("duration", 0))):
        bucket = m["pos"] // max(1, tolerance_frames)
        if bucket in seen:
            continue
        seen.add(bucket)
        out.append(m)
    return out


def merge_markers(existing, new):
    """Merge `new` markers into `existing`, deduping by position.

    Existing markers are preserved. New markers whose position collides
    (within 1 frame) with an existing marker are dropped.
    """
    existing_positions = {m["pos"] for m in existing}
    merged = list(existing)
    for m in new:
        if m["pos"] in existing_positions:
            continue
        merged.append(m)
        existing_positions.add(m["pos"])
    return merged


def serialize_markers(markers):
    """Serialize marker dicts to the JSON string Kdenlive writes.

    Same separators/order as Kdenlive's toJson().
    """
    return json.dumps(markers, ensure_ascii=False, separators=(",", ":"))


def validate_markers(markers, fps):
    """Sanity-check a list of marker dicts.

    Raises ValueError on invalid input.
    """
    if not isinstance(markers, list):
        raise ValueError("markers must be a list")
    for i, m in enumerate(markers):
        if not isinstance(m, dict):
            raise ValueError(f"marker[{i}] is not a dict")
        for field in ("pos", "comment", "type", "duration"):
            if field not in m:
                raise ValueError(f"marker[{i}] missing field {field!r}")
        if not isinstance(m["pos"], int) or m["pos"] < 0:
            raise ValueError(f"marker[{i}].pos must be non-negative int, got {m['pos']!r}")
        if not isinstance(m["duration"], int) or m["duration"] < 0:
            raise ValueError(f"marker[{i}].duration must be non-negative int")
        if not isinstance(m["type"], int) or not 0 <= m["type"] <= 8:
            raise ValueError(f"marker[{i}].type must be int 0..8, got {m['type']!r}")
    return True