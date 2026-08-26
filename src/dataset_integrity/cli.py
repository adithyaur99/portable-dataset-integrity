"""Command-line interface for the dataset integrity experiment."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .core import DatasetIntegrityError, generate_fixture, publish_dataset, validate_dataset


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dataset-integrity",
        description="Publish and validate deterministic file-based datasets.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    generate = subcommands.add_parser(
        "generate", aliases=["g"], help="Generate deterministic synthetic files."
    )
    generate.add_argument("-o", "--output", type=Path, required=True)
    generate.add_argument("-n", "--files", type=int, default=6)
    generate.add_argument("-b", "--bytes-per-file", type=int, default=2048)
    generate.add_argument("--seed", type=int, default=42)

    publish = subcommands.add_parser(
        "publish", aliases=["p"], help="Publish a dataset with integrity metadata."
    )
    publish.add_argument("-s", "--source", type=Path, required=True)
    publish.add_argument("-t", "--target", type=Path, required=True)
    publish.add_argument("-d", "--dataset-id", required=True)
    publish.add_argument("-v", "--version", required=True)

    validate = subcommands.add_parser(
        "validate", aliases=["v"], help="Validate a published dataset."
    )
    validate.add_argument("-t", "--target", type=Path, required=True)
    validate.add_argument("-o", "--output", type=Path)

    return parser


def _emit(payload: dict[str, object], output: Path | None = None) -> None:
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if output is None:
        print(rendered, end="")
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered)
    print(output)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command in {"generate", "g"}:
            path = generate_fixture(
                args.output,
                file_count=args.files,
                bytes_per_file=args.bytes_per_file,
                seed=args.seed,
            )
            _emit({"generated": str(path), "file_count": args.files})
        elif args.command in {"publish", "p"}:
            report = publish_dataset(
                args.source,
                args.target,
                dataset_id=args.dataset_id,
                version=args.version,
            )
            _emit(report.to_dict())
        else:
            report = validate_dataset(args.target)
            _emit(report.to_dict(), args.output)
    except DatasetIntegrityError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0
