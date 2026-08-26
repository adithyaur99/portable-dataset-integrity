from __future__ import annotations

import json
from pathlib import Path

from dataset_integrity.cli import main


def test_cli_generate_publish_validate(tmp_path: Path, capsys) -> None:
    source = tmp_path / "source"
    target = tmp_path / "published"
    report = tmp_path / "validation.json"

    assert main(["generate", "--output", str(source), "--files", "2"]) == 0
    assert (
        main(
            [
                "publish",
                "--source",
                str(source),
                "--target",
                str(target),
                "--dataset-id",
                "demo",
                "--version",
                "v1",
            ]
        )
        == 0
    )
    assert main(["validate", "--target", str(target), "--output", str(report)]) == 0

    payload = json.loads(report.read_text())
    assert payload["valid"] is True
    assert payload["file_count"] == 2
    assert str(report) in capsys.readouterr().out
