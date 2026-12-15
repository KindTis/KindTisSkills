"""도메인별 런타임 JSON과 생성된 기준 비교."""
import argparse
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--compare", type=Path, required=True)
parser.add_argument("--target", action="append", default=[], help="잠금 전에도 비교할 변경 도메인")
args = parser.parse_args()
expected = json.loads((root / "wiki-data-oracle.json").read_text(encoding="utf-8"))
actual = json.loads(args.compare.read_text(encoding="utf-8"))
if not expected or not isinstance(actual, dict) or set(args.target) - expected.keys():
    parser.error("비교할 도메인과 런타임 객체를 확인하세요")
failed = checked = 0
for domain, spec in expected.items():
    required = spec["locked"] or domain in args.target
    match = domain in actual and json.dumps(actual[domain], sort_keys=True) == json.dumps(spec["expected"], sort_keys=True)
    print(domain, "일치" if match else "불일치", "필수" if required else "참고")
    checked += required
    failed += required and not match
if not checked:
    parser.error("잠긴 도메인이 없습니다. --target으로 변경 대상을 지정하세요")
raise SystemExit(int(bool(failed)))
