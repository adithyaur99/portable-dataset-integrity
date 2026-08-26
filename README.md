# Portable Dataset Integrity

A small, reproducible MLOps experiment for publishing file-based datasets with
a stable identity and proving that every published byte is the expected byte.

The experiment deliberately separates two responsibilities:

- **DVC** reproduces and versions the pipeline outputs.
- **The integrity contract** makes the published artifact independently
  verifiable by any runtime that can read files and JSON.

No cloud account, GPU, private data, or external service is required.

## What it demonstrates

- deterministic synthetic dataset generation;
- relative, portable file paths;
- SHA-256 digest and byte size for every shard;
- a deterministic manifest digest;
- a `_PUBLISHED.json` completion marker written last;
- atomic publication through a temporary directory;
- idempotent republishing of identical content;
- refusal to overwrite a different published dataset;
- detection of missing, modified, truncated, duplicated, or unsafe files;
- a three-stage DVC pipeline: generate → publish → validate.

## Quick start

Requirements: Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --group dev
uv run pytest
uv run dvc repro
cat .demo/report.json
```

Expected validation shape:

```json
{
  "dataset_id": "demo",
  "file_count": 6,
  "manifest_sha256": "<deterministic SHA-256>",
  "total_bytes": 12288,
  "valid": true,
  "version": "v1"
}
```

The generated binary fixtures and published dataset are ignored by Git. DVC's
lock file records the reproducible pipeline state.

The tested GitHub Actions definition is kept at `ci/github-actions.yml`. Move it
to `.github/workflows/ci.yml` to activate hosted CI; until then, the commands
above are the verification path.

## Use the CLI directly

```bash
uv run dataset-integrity generate \
  --output /tmp/integrity-source \
  --files 4 \
  --bytes-per-file 1024 \
  --seed 7

uv run dataset-integrity publish \
  --source /tmp/integrity-source \
  --target /tmp/integrity-published \
  --dataset-id public-demo \
  --version v1

uv run dataset-integrity validate \
  --target /tmp/integrity-published
```

## Publication layout

```text
published-dataset/
├── data/
│   ├── group-00/
│   │   └── sample-000.bin
│   └── group-01/
│       └── sample-001.bin
├── manifest.json
└── _PUBLISHED.json
```

Consumers must require the completion marker, verify its manifest digest, and
then verify every manifest entry before treating the dataset as ready.

## Why not rely only on DVC?

DVC is excellent for reproducing pipelines and moving versioned artifacts
between development environments. Training workers, batch jobs, and serving
systems should not all need DVC installed merely to answer: “Is this exact
dataset complete and untampered?” The small JSON contract provides that runtime
boundary while DVC remains the development-time pipeline and versioning tool.

## Scope

This first experiment supports local files only. Object-store support can be
added behind a filesystem adapter without changing the manifest contract.

## Clean-room statement

This repository contains newly written open-source code, generated fixtures,
and generic documentation. It contains no employer code, private data,
production configuration, private identifiers, or internal benchmark results.

## License

MIT
