"""저장된 JSON 페이로드에서 샘플링용 핵심 메타데이터를 추출하는 도구.

대량(수십만~수백만 건) 처리 시에도 메모리 부담을 최소화하도록 스트리밍
파싱을 우선한다. 필요한 필드만 남겨 후속 샘플러 단계로 바로 전달한다.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, List, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

try:  # pylint: disable=ungrouped-imports
    import pandas as pd  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    pd = None  # type: ignore[attr-defined]


@dataclass
class ParsedRecord:
    """단일 JSON 페이로드를 정규화한 메타데이터."""

    json_filename: str
    json_created_at: Optional[str]
    file_id: str
    clip_id: Optional[str]
    media_type: Optional[str]
    file_format: Optional[str]
    mid_category: Optional[str]
    source_mbc: Optional[str]
    length: Optional[str]
    final_tc_out: Optional[str]
    image_file_count: Optional[int]


@dataclass
class ParsedBatch:
    """여러 JSON 페이로드를 한 번에 파싱한 결과."""

    records: List[ParsedRecord]
    table: Any

    def to_dataframe(self):
        """pandas DataFrame 으로 변환한다. pandas 미설치 시 예외 발생."""
        if pd is None:
            raise RuntimeError("pandas 가 설치되어 있지 않아 DataFrame 을 만들 수 없습니다.")
        if isinstance(self.table, pd.DataFrame):
            return self.table
        return pd.DataFrame(self.table)


class JSONMetadataParser:
    """JSON 페이로드를 ``ParsedRecord`` 인스턴스로 변환한다."""

    def __init__(
        self,
    ) -> None:
        pass

    def parse_directory(self, directory: Path) -> ParsedBatch:
        """디렉터리 바로 아래 JSON 파일을 모두 파싱해 ``ParsedBatch`` 로 묶어 반환한다."""
        records = list(self.iter_directory(directory))
        table = _records_to_table(records)
        return ParsedBatch(records=records, table=table)

    def iter_directory(self, directory: Path) -> Iterator[ParsedRecord]:
        """디렉터리를 순회하면서 하위 폴더 포함 모든 JSON 파일을 스트리밍으로 반환한다."""
        for json_path in directory.rglob("*.json"):
            try:
                relative_name = json_path.relative_to(directory).as_posix()
                yield self.parse_file(json_path, json_filename=relative_name)
            except Exception:  # pragma: no cover - defensive logging
                logger.exception("Failed to parse %s", json_path)

    def parse_file(self, json_path: Path, *, json_filename: Optional[str] = None) -> ParsedRecord:
        """단일 JSON 파일을 ``ParsedRecord``로 변환한다."""
        with json_path.open("r", encoding="utf-8") as infile:
            payload = json.load(infile)
        json_created_at = _get_filesystem_created_at(json_path)
        return self._parse_payload(
            payload,
            json_filename=json_filename or json_path.name,
            json_created_at=json_created_at,
        )

    def parse_payloads(
        self,
        payloads: Iterable[Mapping[str, Any]],
        *,
        names: Optional[Iterable[str]] = None,
    ) -> ParsedBatch:
        """이미 로드된 페이로드를 파싱해 ``ParsedBatch`` 로 반환한다."""
        if names is None:
            records = [self._parse_payload(payload) for payload in payloads]
        else:
            records = [
                self._parse_payload(payload, json_filename=name)
                for payload, name in zip(payloads, names)
            ]
        table = _records_to_table(records)
        return ParsedBatch(records=records, table=table)

    def _parse_payload(
        self,
        payload: Mapping[str, Any],
        json_filename: Optional[str] = None,
        json_created_at: Optional[str] = None,
    ) -> ParsedRecord:
        file_id = str(payload.get("file_id") or payload.get("fileId") or "")

        raw_info_block = _ensure_mapping(payload.get("raw_data_info"))
        nested_raw_info = _ensure_mapping(raw_info_block.get("raw_data_info"))
        basic_info = _ensure_mapping(nested_raw_info.get("basic_info"))
        source_media_info = _ensure_mapping(
            raw_info_block.get("source_media_info") or nested_raw_info.get("source_media_info")
        )

        source_data_info = _ensure_mapping(payload.get("source_data_info"))
        ai_generated_info = _ensure_mapping(source_data_info.get("ai_generated_info"))

        media_type = source_media_info.get("media_type") or basic_info.get("file_format")
        file_format = source_media_info.get("file_format") or basic_info.get("file_format")
        clip_id = source_data_info.get("clip_id")
        mid_category = ai_generated_info.get("mid_category")
        source_mbc = source_data_info.get("source_mbc")

        details_block = _ensure_mapping(source_media_info.get("details"))
        length: Optional[str] = None
        final_tc_out: Optional[str] = None
        if _is_video(media_type):
            length = _coerce_optional_str(details_block.get("length"))
            final_tc_out = self._extract_final_tc_out(ai_generated_info)

        image_file_count = None
        if _is_image(media_type):
            image_file_count = self._infer_image_count(payload)

        record_created_at = _ensure_date_string(json_created_at or payload.get("json_created_at"))

        return ParsedRecord(
            json_filename=json_filename or "",
            json_created_at=record_created_at,
            file_id=file_id,
            clip_id=_coerce_optional_str(clip_id),
            media_type=_coerce_optional_str(media_type),
            file_format=_coerce_optional_str(file_format),
            mid_category=_coerce_optional_str(mid_category),
            source_mbc=_coerce_optional_str(source_mbc),
            length=_coerce_optional_str(length),
            final_tc_out=_coerce_optional_str(final_tc_out),
            image_file_count=image_file_count,
        )

    def _extract_final_tc_out(self, ai_generated_info: Mapping[str, Any]) -> Optional[str]:
        """scene_description_auto 의 마지막 ``tc_out`` 값을 반환한다."""
        scene_description = _ensure_sequence(ai_generated_info.get("scene_description_auto"))
        tc_out_values: List[str] = []
        for item in scene_description:
            tc_out = _coerce_optional_str(_ensure_mapping(item).get("tc_out"))
            if tc_out:
                tc_out_values.append(tc_out)
        if tc_out_values:
            return tc_out_values[-1]
        return None

    def _infer_image_count(self, payload: Mapping[str, Any]) -> int:
        """페이로드에서 이미지 수를 최대한 추론한다."""
        source_media_info = _ensure_mapping(
            _ensure_mapping(payload.get("raw_data_info")).get("source_media_info")
        )
        details_block = _ensure_mapping(source_media_info.get("details"))

        image_count = details_block.get("image_count")
        if isinstance(image_count, int) and image_count > 0:
            return image_count

        thumbnail_urls = _ensure_sequence(
            _ensure_mapping(payload.get("source_data_info")).get("clip_proxy_thumbnail_url")
        )
        if thumbnail_urls:
            return len(thumbnail_urls)

        # 메타데이터 단서가 없으면 단일 이미지로 간주한다.
        return 1


def _records_to_table(records: List[ParsedRecord]):
    rows = [asdict(record) for record in records]
    if pd is not None:
        return pd.DataFrame(rows)
    return rows


def _ensure_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    return {}


def _ensure_sequence(value: Any) -> Sequence[Any]:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return value
    return ()


def _coerce_optional_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    return str(value)


def _get_filesystem_created_at(path: Path) -> Optional[str]:
    """파일 시스템 메타데이터에서 생성 시각(없으면 수정 시각)을 ISO 날짜 문자열로 반환한다."""
    try:
        stats = path.stat()
    except (FileNotFoundError, OSError):
        return None

    timestamp = getattr(stats, "st_birthtime", None)
    if timestamp is None:
        timestamp = stats.st_mtime
    try:
        created_at = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    except (OverflowError, ValueError):
        return None
    return created_at.date().isoformat()


def _ensure_date_string(value: Any) -> Optional[str]:
    """값을 YYYY-MM-DD 형식의 문자열로 정규화한다."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, (int, float)):
        try:
            dt_value = datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, ValueError):
            return None
        return dt_value.date().isoformat()

    text = str(value).strip()
    if not text:
        return None

    try:
        normalized = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return normalized.date().isoformat()
    except ValueError:
        pass

    if "T" in text:
        return text.split("T", 1)[0]

    if " " in text:
        return text.split(" ", 1)[0]

    return text


def _is_video(media_type: Any) -> bool:
    return str(media_type).lower() == "video"


def _is_image(media_type: Any) -> bool:
    return str(media_type).lower() == "image"


__all__ = [
    "JSONMetadataParser",
    "ParsedRecord",
]
