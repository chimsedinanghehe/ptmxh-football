"""Print rejected text relations together with entity names and Wikipedia evidence."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _items(value: Any) -> list[str]:
    if value is None:
        return []
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if item is not None]
    return []


def _first(value: Any) -> str | None:
    values = _items(value)
    return values[0] if values else None


def _read(path: Path, label: str) -> pd.DataFrame:
    if not path.exists():
        raise SystemExit(f"Không tìm thấy {label}: {path}")
    return pd.read_parquet(path)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Đọc quan hệ text bị loại và hiển thị lý do cùng câu Wikipedia gốc."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=PROJECT_ROOT / "data/interim/text_candidates.parquet",
        help="File quan hệ parquet.",
    )
    parser.add_argument(
        "--nodes",
        type=Path,
        default=PROJECT_ROOT / "data/interim/nodes.parquet",
        help="File node dùng để đổi entity_id thành tên.",
    )
    parser.add_argument(
        "--evidence",
        type=Path,
        default=PROJECT_ROOT / "data/interim/text_evidence.parquet",
        help="File evidence chứa câu Wikipedia.",
    )
    parser.add_argument(
        "--status",
        choices=("rejected", "candidate", "accepted", "reviewed", "all"),
        default="rejected",
        help="Trạng thái cần xem; mặc định là rejected.",
    )
    parser.add_argument(
        "--relation",
        help="Chỉ xem một loại quan hệ, ví dụ BROKERED_TRANSFER.",
    )
    parser.add_argument(
        "--reason",
        help="Chỉ xem một lý do loại, ví dụ missing_loan_cue.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Số dòng tối đa; dùng 0 để xem tất cả.",
    )
    return parser


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = _parser().parse_args()
    if args.limit < 0:
        raise SystemExit("--limit phải lớn hơn hoặc bằng 0")

    relations = _read(args.input, "file quan hệ")
    nodes = _read(args.nodes, "file node")
    evidence = _read(args.evidence, "file evidence")

    required = {"source_id", "target_id", "relation_type", "verification_status"}
    missing = required - set(relations.columns)
    if missing:
        raise SystemExit(f"File quan hệ thiếu cột: {', '.join(sorted(missing))}")

    if args.status != "all":
        relations = relations[
            relations["verification_status"].astype(str).str.casefold()
            == args.status.casefold()
        ]
    if args.relation:
        relations = relations[
            relations["relation_type"].astype(str).str.casefold()
            == args.relation.casefold()
        ]
    if args.reason:
        relations = relations[
            relations.get("rejection_reason", pd.Series(index=relations.index, dtype=str))
            .fillna("")
            .astype(str)
            .str.casefold()
            == args.reason.casefold()
        ]

    names = {
        str(row.entity_id): str(row.name)
        for row in nodes[["entity_id", "name"]].itertuples(index=False)
    }
    evidence_rows = {
        str(row.evidence_id): row
        for row in evidence.itertuples(index=False)
    }

    total = len(relations)
    shown = relations if args.limit == 0 else relations.head(args.limit)
    print(f"Nguồn: {args.input}")
    print(f"Tìm thấy: {total} quan hệ | Hiển thị: {len(shown)}")

    if shown.empty:
        print("Không có quan hệ phù hợp bộ lọc.")
        return

    for number, row in enumerate(shown.itertuples(index=False), start=1):
        source_id = str(row.source_id)
        target_id = str(row.target_id)
        evidence_id = _first(getattr(row, "evidence_refs", None))
        item = evidence_rows.get(evidence_id or "")
        rules = ", ".join(_items(getattr(row, "rule_ids", None))) or "-"
        reason = getattr(row, "rejection_reason", None) or "-"

        print("\n" + "=" * 88)
        print(
            f"[{number}] {str(row.verification_status).upper()} | "
            f"{row.relation_type}"
        )
        print(f"Nguồn : {names.get(source_id, source_id)} ({source_id})")
        print(f"Đích  : {names.get(target_id, target_id)} ({target_id})")
        print(f"Lý do : {reason}")
        print(f"Rule   : {rules}")
        if item is not None:
            print(f"Mục    : {getattr(item, 'section', None) or '-'}")
            print(f"Câu    : {item.sentence}")
            print(f"URL    : {item.source_url}")
        else:
            print(f"Evidence: {evidence_id or 'không có'}")


if __name__ == "__main__":
    main()
