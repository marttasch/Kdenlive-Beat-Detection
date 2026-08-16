"""Beat detection using librosa.

Extracted from beatfinder.py to allow reuse without CLI coupling.
"""
import datetime
import os

import librosa
import numpy as np

SUPPORTED_FORMATS = ['.wav', '.mp3', '.flac']


def validate_audio_file(filepath):
    """Validate that the audio file exists and has a supported extension."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext not in SUPPORTED_FORMATS:
        raise ValueError(
            f"Unsupported audio format: {ext!r}. "
            f"Supported: {', '.join(SUPPORTED_FORMATS)}"
        )
    if not os.path.isfile(filepath):
        raise FileNotFoundError(f"Audio file not found: {filepath}")
    return True


def parse_delta(s):
    """Parse HH:MM:SS offset string to timedelta."""
    try:
        date = datetime.datetime.strptime(s, "%H:%M:%S")
    except ValueError as e:
        raise ValueError(
            f"Invalid offset format {s!r}. Use HH:MM:SS"
        ) from e
    return datetime.timedelta(hours=date.hour, minutes=date.minute, seconds=date.second)


def detect_beats(input_file, bpm=None, tightness=100):
    """Detect beats in an audio file.

    Returns:
        (bpm_value, beat_times_array, beat_frames_array)

    bpm_value: float
    beat_times: np.ndarray of seconds (source audio time)
    beat_frames: np.ndarray of librosa frame indices
    """
    validate_audio_file(input_file)
    y, sr = librosa.load(input_file)
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr, bpm=bpm, tightness=tightness)
    beat_times = librosa.frames_to_time(beat_frames, sr=sr)
    bpm_value = float(tempo[0]) if hasattr(tempo, '__len__') else float(tempo)
    return bpm_value, beat_times, beat_frames