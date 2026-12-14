"""
Adaption Labs QA & Bulletin Helper (`scripts/adaption_qa.py`).
Strictly opt-in CLI helper for:
1. Checking all SMS templates in `app/alerts/templates.json` against the 2-segment UCS-2 limit (134 chars).
2. Optional `ADAPTION_API_KEY` localization/back-translation review notes or unstructured bulletin parsing.
Never modifies approved templates or fabricates hydrological observations.
"""

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, List

import requests

from app.services.alert_service import TEMPLATES_PATH, compute_sms_segments

ADAPTION_API_BASE = os.getenv("ADAPTION_API_URL", "https://api.prod.adaptionlabs.ai/api/v1")


def check_template_lengths(templates_path: Path = TEMPLATES_PATH) -> List[Dict[str, Any]]:
    data = json.loads(templates_path.read_text(encoding="utf-8"))
    report: List[Dict[str, Any]] = []
    for level, langs in data.get("templates", {}).items():
        for lang, item in langs.items():
            sample = item["text"].format(
                village="Arambagh",
                river="Darakeswar",
                window="24-48 hrs",
                emergency="112",
                level=level.upper(),
            )
            seg = compute_sms_segments(sample)
            report.append({
                "level": level,
                "language": lang,
                "status": item.get("status", "draft"),
                "char_count": seg["char_count"],
                "segments": seg["segments"],
                "encoding": seg["encoding"],
                "fits_two_segments": seg["fits_in_two_segments"],
            })
    return report


def run_adaption_localization_qa(templates_path: Path = TEMPLATES_PATH, out_path: Path = Path("docs/ADAPTION_REVIEW_NOTES.md")) -> Path:
    api_key = os.getenv("ADAPTION_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ADAPTION_API_KEY is not configured in .env or environment.")

    rows = check_template_lengths(templates_path)
    payload = {
        "name": "JalSanket 5-Language SMS QA Audit",
        "description": "Back-translate and verify clarity & brevity (<=134 UCS-2 chars) across en, hi, bn, bho, mai.",
        "records": rows,
    }
    resp = requests.post(
        f"{ADAPTION_API_BASE}/datasets/invent",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    resp.raise_for_status()
    result = resp.json()

    lines = [
        "# Adaption Labs Localization QA Notes (Draft Review Only)",
        "",
        "Generated for human native-speaker sign-off; does not auto-modify approved templates.",
        "",
        f"- Adaption dataset ID: `{result.get('dataset_id', 'submitted')}`",
        "",
        "| Level | Lang | Segments | Chars | Encoding | Fits <= 2 |",
        "|---|---|---:|---:|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| `{r['level']}` | `{r['language']}` | {r['segments']} | {r['char_count']} | {r['encoding']} | {r['fits_two_segments']} |"
        )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="JalSanket SMS length audit & optional Adaption Labs QA helper")
    parser.add_argument("--check-lengths", action="store_true", help="Offline SMS segment/length audit across all templates")
    parser.add_argument("--localize", action="store_true", help="Submit QA audit request via ADAPTION_API_KEY")
    args = parser.parse_args()

    if args.check_lengths or not args.localize:
        rows = check_template_lengths()
        for r in rows:
            print(f"{r['level']:7s} | {r['language']:3s} | {r['char_count']:3d} chars | {r['segments']} seg ({r['encoding']}) | fits={r['fits_two_segments']}")

    if args.localize:
        out = run_adaption_localization_qa()
        print(f"Wrote Adaption QA notes to {out}")


if __name__ == "__main__":
    main()
