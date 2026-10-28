"""Command line interface: `uv run swissvoice <command>`."""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from .config import REPO_ROOT, Settings, get_settings


def _cmd_serve(args: argparse.Namespace, settings: Settings) -> int:
    import uvicorn

    from .logging_setup import configure_logging

    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    problem = settings.check_bind_safety()
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 2
    configure_logging(settings.log_level)
    from .main import create_app

    app = create_app(settings)
    print(f"SwissVoice listening on http://{settings.host}:{settings.port}", flush=True)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
        server_header=False,
    )
    return 0


def _cmd_providers(_args: argparse.Namespace, settings: Settings) -> int:
    from .providers import build_registry

    for provider in build_registry(settings).all():
        status = provider.status()
        state = "available" if status.available else f"unavailable ({status.reason})"
        print(f"{provider.id:15} {provider.model_name:32} {state}")
        if status.detail and not status.available:
            print(f"{'':15} {status.detail}")
    return 0


def _cmd_download_model(args: argparse.Namespace, settings: Settings) -> int:
    from .providers.whisper_local import dependency_installed, locate_model

    if not dependency_installed():
        print("error: faster-whisper is not installed. Run: uv sync --extra local", file=sys.stderr)
        return 2
    settings.whisper_model = args.model or settings.whisper_model
    settings.whisper_download_root.mkdir(parents=True, exist_ok=True)
    print(
        f"Downloading Whisper model '{settings.whisper_model}' to "
        f"{settings.whisper_download_root} (this can take several minutes)...",
        flush=True,
    )
    path = locate_model(settings, allow_download=True)
    print(f"Model ready: {path}")
    if args.model and args.model != get_settings().whisper_model:
        print(f"Set SWISSVOICE_WHISPER_MODEL={args.model} in .env to use it.")
    return 0


def _cmd_evaluate(args: argparse.Namespace, settings: Settings) -> int:
    from .evaluation.manifest import load_hypotheses, load_manifest
    from .evaluation.report import write_results
    from .evaluation.runner import describe_run, evaluate_hypotheses, evaluate_live, summarize
    from .providers import OutputStyle, build_registry

    manifest_path = Path(args.manifest).resolve()
    try:
        entries = load_manifest(manifest_path)
        hypotheses = load_hypotheses(Path(args.hypotheses)) if args.hypotheses else None
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc.filename}", file=sys.stderr)
        return 2
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    metadata: dict[str, object] = {
        "manifest": str(manifest_path),
        "started_at": datetime.now(UTC).isoformat(),
        "use_term_hints": bool(args.use_term_hints),
    }

    if hypotheses is not None:
        try:
            rows = evaluate_hypotheses(entries, hypotheses)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        metadata["mode"] = "offline (pre-computed hypotheses)"
        metadata["hypotheses"] = str(Path(args.hypotheses).resolve())
    else:
        if not args.providers:
            print("error: --providers is required unless --hypotheses is given", file=sys.stderr)
            return 2
        provider_ids = [p.strip() for p in args.providers.split(",") if p.strip()]
        registry = build_registry(settings)
        cloud = [
            pid
            for pid in provider_ids
            if (p := registry.get(pid)) is not None and p.kind == "cloud"
        ]
        if cloud and not args.allow_cloud:
            print(
                f"error: {', '.join(cloud)} sends audio to a third party and incurs API costs. "
                "Re-run with --allow-cloud to confirm.",
                file=sys.stderr,
            )
            return 2
        styles = [OutputStyle(s.strip()) for s in args.styles.split(",") if s.strip()]
        language = settings.default_language if args.language is None else args.language
        rows = evaluate_live(
            entries,
            manifest_path.parent,
            registry,
            provider_ids,
            styles,
            settings,
            language or None,
            use_term_hints=args.use_term_hints,
        )
        metadata["mode"] = "live (providers called)"
        metadata["providers"] = provider_ids
        metadata["styles"] = [s.value for s in styles]
        metadata["language"] = language or "auto"
        metadata.update(describe_run(settings, provider_ids))

    summaries = summarize(rows)
    out_dir = (
        Path(args.out)
        if args.out
        else (REPO_ROOT / "eval-results" / datetime.now().strftime("%Y%m%d-%H%M%S"))
    )
    paths = write_results(rows, summaries, out_dir, metadata)
    print(f"\n{len(rows)} results written:")
    for name, path in paths.items():
        print(f"  {name:12} {path}")
    for s in summaries:
        wer = f"{s.corpus_wer * 100:.1f}%" if s.corpus_wer is not None else "n/a"
        print(f"  {s.provider}/{s.output_style}: {s.succeeded}/{s.items} ok, WER {wer}")
    return 0


def _cmd_purge(args: argparse.Namespace, settings: Settings) -> int:
    from .db import create_db_engine, create_session_factory
    from .service import purge_all

    if not args.yes:
        print(
            "This permanently deletes ALL recordings, transcriptions, references and stored "
            f"audio in {settings.data_dir}.\nRe-run with --yes to confirm.",
            file=sys.stderr,
        )
        return 2
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_db_engine(settings.resolved_database_url)
    with create_session_factory(engine)() as session:
        count = purge_all(session, settings)
    engine.dispose()
    print(f"Deleted {count} recordings and all associated data.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="swissvoice", description="SwissVoice V0.1")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the API (and built frontend)")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.set_defaults(func=_cmd_serve)

    providers = sub.add_parser("providers", help="Show provider availability")
    providers.set_defaults(func=_cmd_providers)

    download = sub.add_parser("download-model", help="Download a faster-whisper model")
    download.add_argument("model", nargs="?", help="e.g. small, medium, large-v3-turbo")
    download.set_defaults(func=_cmd_download_model)

    evaluate = sub.add_parser("evaluate", help="Evaluate providers against a dataset manifest")
    evaluate.add_argument("--manifest", required=True)
    evaluate.add_argument("--providers", help="Comma-separated provider ids")
    evaluate.add_argument("--hypotheses", help="JSONL of pre-computed outputs (no providers)")
    evaluate.add_argument("--styles", default="standard_german")
    evaluate.add_argument("--language", help="ISO-639-1 hint, '' for auto (default: de)")
    evaluate.add_argument("--use-term-hints", action="store_true")
    evaluate.add_argument("--allow-cloud", action="store_true")
    evaluate.add_argument("--out", help="Output directory")
    evaluate.set_defaults(func=_cmd_evaluate)

    purge = sub.add_parser("purge", help="Delete all local recordings and transcription data")
    purge.add_argument("--yes", action="store_true")
    purge.set_defaults(func=_cmd_purge)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    return int(args.func(args, settings))


if __name__ == "__main__":
    raise SystemExit(main())
