"""Audio clip discovery and source-time -> timeline-time mapping.

A "clip" is an instance of an audio file placed on a track.
The same source file may be used by multiple clips (re-using the same audio).

For each clip we discover:
    source_path          absolute (resolved) or original path
    source_in_frames     entry 'in' attribute
    source_out_frames    entry 'out' attribute
    timeline_start_frame sum of preceding blanks + prior entry durations
    timeline_duration    out - in + 1 (MLT convention: inclusive)
    track_kind           'audio' or 'video'

Beat mapping:
    source beat at time t (seconds) maps to timeline frame:

        timeline_frame = timeline_start_frame
                          + (seconds_to_frames(t, fps) - source_in_frames)

    Only beats whose [timeline_frame, timeline_frame + 1) lies within
    [timeline_start_frame, timeline_start_frame + timeline_duration) are kept.
"""
import os
import re
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree as ET

from kdenlive_project import timecode_to_frames


def _resolve_resource(resource, project_path):
    """Resolve an MLT resource value to a local file path.

    Handles:
      - absolute path
      - relative path (relative to project dir)
      - file:// URL
      - URI-encoded spaces and non-ASCII
      - speed prefix e.g. "1.5:/path/to/file.mp3"
    """
    if not resource:
        return None
    s = resource.strip()
    
    # Kdenlive speed prefix checking: "1.50000:/path/to/..."
    # We safely strip it if we detect a colon before slashes where it parses as float.
    # On Windows, C:/ is handled carefully.
    colon_idx = s.find(":")
    if colon_idx > 0 and not s.startswith("file://") and not s.startswith("http"):
        prefix = s[:colon_idx]
        try:
            float(prefix)
            s = s[colon_idx+1:]
        except ValueError:
            pass

    if s.startswith("file://"):
        parsed = urlparse(s)
        path = unquote(parsed.path)
        if parsed.netloc:
            path = f"{parsed.netloc}{path}"
        return path
    if "://" in s:
        # other URL schemes (http, https, ...) -- not local
        return None
    # ordinary path
    decoded = unquote(s)
    if os.path.isabs(decoded):
        return decoded
    base = os.path.dirname(project_path)
    return os.path.normpath(os.path.join(base, decoded))


def _entry_timeline_start(playlist, entry_index, fps):
    """Sum durations of blanks + prior entries up to (but not including) entry_index.

    MLT entry duration = (out - in + 1) frames (inclusive).
    blank length = integer frame count.
    """
    pos = 0
    children = list(playlist)
    for i in range(entry_index):
        c = children[i]
        if c.tag == "blank":
            pos += timecode_to_frames(c.get("length", "0"), fps)
        elif c.tag == "entry":
            try:
                in_f = timecode_to_frames(c.get("in", "0"), fps)
                out_f = timecode_to_frames(c.get("out", "0"), fps)
                pos += out_f - in_f + 1
            except Exception:
                pass
    return pos


def _is_audio_track(tractor):
    """True if a tractor represents an audio track (kdenlive:audio_track=1)."""
    for prop in tractor.iter("property"):
        if prop.get("name") == "kdenlive:audio_track" and (prop.text or "").strip() == "1":
            return True
    return False


def _track_kind(track_tractor):
    return "audio" if _is_audio_track(track_tractor) else "video"


def _entry_clip_name(entry):
    for prop in entry.iter("property"):
        if prop.get("name") == "kdenlive:clipname":
            return (prop.text or "").strip() or None
    return None


def discover_audio_clips(project, project_path):
    """Walk all tractors and collect audio clip instances.

    Returns list of dicts:
        {
            'track_id', 'track_kind', 'entry_id', 'producer_id',
            'source_path', 'source_in_frames', 'source_out_frames',
            'timeline_start_frame', 'timeline_duration',
            'source_exists' (bool|None), 'source_filename' (str|None)
        }

    The list may contain the same source_path multiple times if the
    same audio file is used in multiple clip instances.
    """
    clips = []
    profile_fps = project.fps

    # Map producer_id -> resource path  (and chain_id -> underlying producer)
    producer_resource = {}
    producer_speed = {}
    
    for elt in project.root.iter():
        if elt.tag in ("producer", "chain"):
            pid = elt.get("id")
            if not pid:
                continue
            
            speed = 1.0
            resource = ""
            for prop in elt.iter("property"):
                pname = prop.get("name")
                if pname == "resource":
                    resource = prop.text or ""
                elif pname == "warp_speed":
                    try:
                        speed = float(prop.text or "1.0")
                    except ValueError:
                        pass
            
            # Sometimes speed is passed via the resource string "0.5:/file.mp3"
            if resource and not resource.startswith("file://") and not resource.startswith("http"):
                colon_idx = resource.find(":")
                if colon_idx > 0:
                    try:
                        parsed_speed = float(resource[:colon_idx])
                        # Prefer warp_speed property if both exist, but fallback to resource prefix
                        if speed == 1.0:
                            speed = parsed_speed
                    except ValueError:
                        pass

            resolved = _resolve_resource(resource, project_path)
            producer_resource[pid] = resolved
            producer_speed[pid] = speed

    # Tractor order in the XML: sequence tractor last, each track tractor before it.
    # Inside each track tractor: <track producer="playlistN"/> referencing a <playlist id="playlistN"/>.
    # Audio tracks have kdenlive:audio_track=1.
    for tractor in project.root.iter("tractor"):
        kind = _track_kind(tractor)
        if kind != "audio":
            continue
        tractor_id = tractor.get("id", "?")
        for track_elt in tractor.findall("track"):
            playlist_id = track_elt.get("producer")
            if not playlist_id:
                continue
            playlist = None
            for p in project.root.iter("playlist"):
                if p.get("id") == playlist_id:
                    playlist = p
                    break
            if playlist is None:
                continue
            for idx, entry in enumerate(list(playlist)):
                if entry.tag != "entry":
                    continue
                producer_id = entry.get("producer")
                resource = producer_resource.get(producer_id)
                speed = producer_speed.get(producer_id, 1.0)
                if not resource:
                    # may be a placeholder; skip
                    continue
                # only accept local files that look like audio paths
                ext = os.path.splitext(resource)[1].lower()
                if ext not in (".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".aiff"):
                    # still keep -- but mark missing/unknown
                    pass
                in_f = timecode_to_frames(entry.get("in", "0"), profile_fps)
                out_f = timecode_to_frames(entry.get("out", "0"), profile_fps)
                tl_start = _entry_timeline_start(playlist, idx, profile_fps)
                dur = out_f - in_f + 1
                exists = os.path.isfile(resource) if resource else False
                clips.append({
                    "track_id": tractor_id,
                    "track_kind": kind,
                    "entry_id": f"{playlist_id}#{idx}",
                    "producer_id": producer_id,
                    "playlist_id": playlist_id,
                    "entry_index": idx,
                    "source_path": resource,
                    "source_filename": os.path.basename(resource) if resource else None,
                    "source_in_frames": in_f,
                    "source_out_frames": out_f,
                    "source_in_seconds": in_f / profile_fps,
                    "source_out_seconds": out_f / profile_fps,
                    "timeline_start_frame": tl_start,
                    "timeline_start_seconds": tl_start / profile_fps,
                    "timeline_duration": dur,
                    "timeline_duration_seconds": dur / profile_fps,
                    "speed": speed,
                    "source_exists": exists if resource else None,
                    "clip_name": _entry_clip_name(entry),
                })
    return clips


def seconds_to_frames(seconds, fps):
    """Convert seconds to integer frame count at fps."""
    return int(round(seconds * fps))


def map_beats_to_timeline(beat_times_seconds, clip, fps):
    """Map source beat times to timeline frame numbers for a clip.

    timeline_frame = clip.timeline_start_frame + ( (seconds_to_frames(beat_time, fps) / speed) - clip.source_in_frames )

    Only beats whose mapped frame lies within
    [clip.timeline_start_frame, clip.timeline_start_frame + clip.timeline_duration)
    are returned.
    """
    if fps <= 0:
        raise ValueError(f"Invalid FPS: {fps}")
    in_f = clip["source_in_frames"]
    speed = clip.get("speed", 1.0)
    if speed <= 0:
        speed = 1.0  # fallback to prevent divbyzero
        
    tl_start = clip["timeline_start_frame"]
    tl_end = tl_start + clip["timeline_duration"]  # exclusive
    out = []
    for t in beat_times_seconds:
        # Source beat absolute frame
        source_frame = seconds_to_frames(t, fps)
        # Convert source frame to warped timeline scale
        warped_beat_frame = source_frame / speed
        # Offset by the warped entry start point
        f = int(round(warped_beat_frame - in_f)) + tl_start
        
        if tl_start <= f < tl_end:
            out.append(f)
    return out


def merge_clips_by_source(clips):
    """Group clip instances by source_path.

    Returns list of (source_path, [clip1, clip2, ...]).
    Preserves first-seen order of source paths.
    """
    groups = {}
    order = []
    for c in clips:
        key = c["source_path"]
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(c)
    return [(k, groups[k]) for k in order]


def seconds_to_timecode(s, fps):
    """Seconds -> HH:MM:SS.fff timecode."""
    from kdenlive_project import frames_to_timecode
    return frames_to_timecode(seconds_to_frames(s, fps), fps)