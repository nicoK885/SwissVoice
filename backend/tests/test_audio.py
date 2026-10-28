from __future__ import annotations

import wave
from pathlib import Path

import pytest
from conftest import encode_audio, make_wav

from swissvoice.audio import (
    AudioWorkspace,
    PreparedAudio,
    convert_to_wav,
    detect_container,
    probe_audio,
)
from swissvoice.errors import ApiError


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", "wav"),
        (b"\x1a\x45\xdf\xa3" + b"\x00" * 12, "webm"),
        (b"OggS" + b"\x00" * 12, "ogg"),
        (b"fLaC" + b"\x00" * 12, "flac"),
        (b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 4, "mp4"),
        (b"ID3\x04" + b"\x00" * 12, "mp3"),
        (b"\xff\xfb\x90\x00" + b"\x00" * 12, "mp3"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 8, None),
        (b"hello world, not audio", None),
        (b"short", None),
    ],
)
def test_detect_container(header: bytes, expected: str | None) -> None:
    assert detect_container(header) == expected


@pytest.mark.parametrize("fmt", ["webm", "mp4", "ogg"])
def test_probe_measures_duration_by_decoding(fmt: str, tmp_path: Path) -> None:
    # Live-recorded WebM has no duration header, so the probe must decode.
    data = encode_audio(make_wav(2.0), fmt, tmp_path)
    path = tmp_path / f"probe.{fmt}"
    path.write_bytes(data)
    info = probe_audio(path, max_seconds=120)
    assert info.duration_seconds == pytest.approx(2.0, abs=0.1)
    assert info.channels == 1


def test_probe_wav(tmp_path: Path) -> None:
    path = tmp_path / "a.wav"
    path.write_bytes(make_wav(1.5))
    info = probe_audio(path, max_seconds=120)
    assert info.duration_seconds == pytest.approx(1.5, abs=0.01)
    assert info.codec == "pcm_s16le"


def test_probe_rejects_too_long(tmp_path: Path) -> None:
    path = tmp_path / "long.wav"
    path.write_bytes(make_wav(3.0))
    with pytest.raises(ApiError) as exc:
        probe_audio(path, max_seconds=2)
    assert exc.value.code == "recording_too_long"
    assert exc.value.status_code == 422


def test_probe_rejects_corrupt_file(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.webm"
    path.write_bytes(b"\x1a\x45\xdf\xa3" + b"\x07garbage" * 100)
    with pytest.raises(ApiError) as exc:
        probe_audio(path, max_seconds=120)
    assert exc.value.code == "invalid_audio"


def test_convert_to_wav(tmp_path: Path) -> None:
    src = tmp_path / "in.webm"
    src.write_bytes(encode_audio(make_wav(1.0, rate=22_050), "webm", tmp_path))
    out = convert_to_wav(src, tmp_path / "out.wav")
    with wave.open(str(out)) as w:
        assert w.getframerate() == 16_000
        assert w.getnchannels() == 1
        assert w.getnframes() / w.getframerate() == pytest.approx(1.0, abs=0.05)


def test_workspace_converts_once_and_cleans_up(tmp_path: Path) -> None:
    workspace = AudioWorkspace(tmp_path / "tmp")
    src = workspace.path("upload.webm")
    src.write_bytes(encode_audio(make_wav(1.0), "webm", tmp_path))
    audio = PreparedAudio(src, "webm", src.stat().st_size, 1.0, 48_000, 1, "opus")

    assert workspace.as_container(audio, frozenset({"webm"})) is audio
    first = workspace.as_container(audio, frozenset({"wav"}))
    second = workspace.as_container(audio, frozenset({"wav"}))
    assert first is second
    assert first.container == "wav"
    assert first.filename == "recording.wav"

    with pytest.raises(ApiError):
        workspace.as_container(audio, frozenset({"mp3"}))

    workspace.close()
    assert not workspace.dir.exists()
