"""Audio upload validation, probing and normalisation.

Browsers record in different containers (Chrome/Edge/Firefox: WebM/Opus or Ogg/Opus,
iPhone Safari: MP4/AAC), so the server never trusts the declared content type alone.
The container is detected from magic bytes and the duration is measured by decoding,
because live-recorded WebM files carry no duration in their header.

Decoding and conversion use PyAV, which bundles the FFmpeg libraries, so no system
FFmpeg installation is required.
"""

from __future__ import annotations

import contextlib
import logging
import uuid
import wave
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import av
from fastapi import UploadFile

from .errors import ApiError

logger = logging.getLogger("swissvoice.audio")

CHUNK_SIZE = 64 * 1024

# Container -> (file extension, canonical MIME type)
CONTAINERS: dict[str, tuple[str, str]] = {
    "webm": ("webm", "audio/webm"),
    "ogg": ("ogg", "audio/ogg"),
    "mp4": ("mp4", "audio/mp4"),
    "wav": ("wav", "audio/wav"),
    "mp3": ("mp3", "audio/mpeg"),
    "flac": ("flac", "audio/flac"),
}

ALLOWED_DECLARED_TYPES = {
    "audio/webm",
    "video/webm",
    "audio/ogg",
    "application/ogg",
    "audio/mp4",
    "video/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/aac",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/vnd.wave",
    "audio/mpeg",
    "audio/mp3",
    "audio/flac",
    "audio/x-flac",
    "application/octet-stream",
    "",
}


@dataclass(frozen=True)
class AudioInfo:
    duration_seconds: float
    sample_rate: int
    channels: int
    codec: str


@dataclass(frozen=True)
class PreparedAudio:
    """A validated audio file on disk, owned by the server."""

    path: Path
    container: str
    size_bytes: int
    duration_seconds: float
    sample_rate: int
    channels: int
    codec: str

    @property
    def extension(self) -> str:
        return CONTAINERS[self.container][0]

    @property
    def content_type(self) -> str:
        return CONTAINERS[self.container][1]

    @property
    def filename(self) -> str:
        return f"recording.{self.extension}"


def detect_container(header: bytes) -> str | None:
    """Identify the audio container from its leading bytes."""
    if len(header) < 12:
        return None
    if header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return "wav"
    if header[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    if header[:4] == b"OggS":
        return "ogg"
    if header[:4] == b"fLaC":
        return "flac"
    if header[4:8] == b"ftyp":
        return "mp4"
    if header[:3] == b"ID3" or (header[0] == 0xFF and (header[1] & 0xE0) == 0xE0):
        return "mp3"
    return None


def base_content_type(content_type: str | None) -> str:
    return (content_type or "").split(";", 1)[0].strip().lower()


async def save_upload_limited(upload: UploadFile, dest: Path, max_bytes: int) -> int:
    """Stream an upload to `dest`, aborting as soon as it exceeds `max_bytes`."""
    size = 0
    try:
        with dest.open("wb") as fh:
            while chunk := await upload.read(CHUNK_SIZE):
                size += len(chunk)
                if size > max_bytes:
                    limit_mb = max_bytes / (1024 * 1024)
                    raise ApiError(
                        413,
                        "upload_too_large",
                        f"The audio file exceeds the maximum size of {limit_mb:g} MB.",
                        {"max_bytes": max_bytes},
                    )
                fh.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return size


def probe_audio(path: Path, max_seconds: float) -> AudioInfo:
    """Decode the first audio stream to measure its real duration.

    Decoding stops shortly after `max_seconds` so oversized inputs are rejected
    without decoding them completely.
    """
    try:
        with av.open(str(path), mode="r") as container:
            if not container.streams.audio:
                raise ApiError(422, "invalid_audio", "The file contains no audio track.")
            stream = container.streams.audio[0]
            codec = stream.codec_context.name
            sample_rate = int(stream.codec_context.sample_rate or 0)
            channels = int(stream.codec_context.channels or 0)
            seconds = 0.0
            for frame in container.decode(stream):
                rate = frame.sample_rate or sample_rate
                if rate:
                    seconds += frame.samples / rate
                if seconds > max_seconds + 1.0:
                    break
    except ApiError:
        raise
    except (av.FFmpegError, ValueError, OSError) as exc:
        logger.info("audio_decode_failed", extra={"error_type": type(exc).__name__})
        raise ApiError(
            422, "invalid_audio", "The audio file could not be decoded. It may be corrupt."
        ) from exc

    if seconds <= 0.05:
        raise ApiError(422, "invalid_audio", "The recording contains no audible duration.")
    if seconds > max_seconds:
        raise ApiError(
            422,
            "recording_too_long",
            f"The recording is longer than the maximum of {max_seconds:.0f} seconds.",
            {"max_seconds": max_seconds, "duration_seconds": round(seconds, 2)},
        )
    return AudioInfo(
        duration_seconds=round(seconds, 3),
        sample_rate=sample_rate,
        channels=channels,
        codec=codec,
    )


def decode_pcm16_mono(source: Path, sample_rate: int = 16_000) -> bytes:
    """Decode the first audio stream to little-endian 16-bit mono PCM."""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
    chunks: list[bytes] = []
    try:
        with av.open(str(source), mode="r") as container:
            stream = container.streams.audio[0]
            for frame in container.decode(stream):
                for resampled in resampler.resample(frame):
                    chunks.append(bytes(resampled.planes[0])[: resampled.samples * 2])
            for resampled in resampler.resample(None):
                chunks.append(bytes(resampled.planes[0])[: resampled.samples * 2])
    except (av.FFmpegError, ValueError, OSError, IndexError) as exc:
        raise ApiError(422, "invalid_audio", "The audio file could not be decoded.") from exc
    return b"".join(chunks)


def convert_to_wav(source: Path, dest: Path, sample_rate: int = 16_000) -> Path:
    """Decode any supported input and write 16-bit mono PCM WAV."""
    pcm = decode_pcm16_mono(source, sample_rate)
    try:
        with wave.open(str(dest), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(sample_rate)
            out.writeframes(pcm)
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise ApiError(422, "invalid_audio", "The audio file could not be converted.") from exc
    return dest


class AudioWorkspace:
    """Per-request scratch directory for uploads and conversions.

    Everything inside is removed when the workspace closes, unless a file has been
    moved out explicitly (audio retention).
    """

    def __init__(self, tmp_root: Path) -> None:
        tmp_root.mkdir(parents=True, exist_ok=True)
        self.dir = tmp_root / uuid.uuid4().hex
        self.dir.mkdir()
        self._conversions: dict[str, PreparedAudio] = {}

    def path(self, name: str) -> Path:
        return self.dir / name

    def as_container(self, audio: PreparedAudio, supported: frozenset[str]) -> PreparedAudio:
        """Return the audio in a container the consumer supports, converting once if needed."""
        if audio.container in supported:
            return audio
        if "wav" not in supported:
            raise ApiError(
                415,
                "unsupported_media_type",
                "This provider cannot process the uploaded audio format.",
            )
        cached = self._conversions.get("wav")
        if cached is None:
            wav_path = convert_to_wav(audio.path, self.path("normalized.wav"))
            cached = PreparedAudio(
                path=wav_path,
                container="wav",
                size_bytes=wav_path.stat().st_size,
                duration_seconds=audio.duration_seconds,
                sample_rate=16_000,
                channels=1,
                codec="pcm_s16le",
            )
            self._conversions["wav"] = cached
        return cached

    def close(self) -> None:
        for child in self.dir.iterdir():
            with contextlib.suppress(OSError):
                child.unlink()
        with contextlib.suppress(OSError):
            self.dir.rmdir()


@contextlib.contextmanager
def audio_workspace(tmp_root: Path) -> Iterator[AudioWorkspace]:
    workspace = AudioWorkspace(tmp_root)
    try:
        yield workspace
    finally:
        workspace.close()


async def receive_audio(
    upload: UploadFile,
    workspace: AudioWorkspace,
    *,
    max_bytes: int,
    max_seconds: float,
) -> PreparedAudio:
    """Validate an uploaded file and return it as server-owned `PreparedAudio`."""
    declared = base_content_type(upload.content_type)
    if declared not in ALLOWED_DECLARED_TYPES:
        raise ApiError(
            415,
            "unsupported_media_type",
            "Unsupported file type. Upload a WebM, Ogg, MP4/M4A, WAV, MP3 or FLAC recording.",
            {"content_type": declared},
        )

    raw_path = workspace.path("upload.bin")
    size = await save_upload_limited(upload, raw_path, max_bytes)
    if size == 0:
        raise ApiError(400, "empty_upload", "The uploaded audio file is empty.")

    with raw_path.open("rb") as fh:
        header = fh.read(16)
    container = detect_container(header)
    if container is None:
        raise ApiError(
            415,
            "unsupported_media_type",
            "The file is not a recognised audio format.",
            {"content_type": declared},
        )

    final_path = workspace.path(f"upload.{CONTAINERS[container][0]}")
    raw_path.replace(final_path)
    info = probe_audio(final_path, max_seconds)
    return PreparedAudio(
        path=final_path,
        container=container,
        size_bytes=size,
        duration_seconds=info.duration_seconds,
        sample_rate=info.sample_rate,
        channels=info.channels,
        codec=info.codec,
    )


def prepare_local_file(path: Path, workspace: AudioWorkspace, max_seconds: float) -> PreparedAudio:
    """Validate a local file (used by the evaluation CLI, never by the HTTP API)."""
    with path.open("rb") as fh:
        header = fh.read(16)
    container = detect_container(header)
    if container is None:
        raise ApiError(415, "unsupported_media_type", f"Unrecognised audio format: {path.name}")
    copy = workspace.path(f"input.{CONTAINERS[container][0]}")
    copy.write_bytes(path.read_bytes())
    info = probe_audio(copy, max_seconds)
    return PreparedAudio(
        path=copy,
        container=container,
        size_bytes=copy.stat().st_size,
        duration_seconds=info.duration_seconds,
        sample_rate=info.sample_rate,
        channels=info.channels,
        codec=info.codec,
    )
