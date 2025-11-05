"""파서 패키지를 CLI 로 실행할 수 있도록 하는 진입점."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Iterable, Optional

from metadata_parser import JSONMetadataParser


def main(argv: Optional[Iterable[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description="JSON 메타데이터를 파싱해 결과를 표준 출력으로 보여준다."
    )
    parser.add_argument(
        "directory",
        nargs="?",
        default="./data/mbc_json",
        help="파싱할 JSON 디렉터리 경로 (기본값: rapa_json_sampler/data/example)",
    )
    args = parser.parse_args(argv)

    target_dir = Path(args.directory)
    if not target_dir.exists():
        raise SystemExit(f"대상 디렉터리를 찾을 수 없습니다: {target_dir}")

    metadata_parser = JSONMetadataParser()
    batch = metadata_parser.parse_directory(target_dir)

    print("=== Parsed Records ===")
    for record in batch.records:
        print(record)

    print("\n=== Aggregated Table ===")
    try:
        table = batch.to_dataframe()
        print(table)
    except RuntimeError:
        print(batch.table)
        print("\n(pandas 설치 시 표 형태로 확인할 수 있습니다.)")


if __name__ == "__main__":
    main()
