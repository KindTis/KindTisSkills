"""지정한 Codex JSONL만 합산한다. 대화 본문과 파일 경로는 출력하지 않는다."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


def timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not result.tzinfo:
        raise ValueError("시간대가 포함된 ISO 시각 필요")
    return result


def summarize(paths, start, end):
    groups = defaultdict(Counter)
    sessions = defaultdict(set)
    seen = set()
    times = []
    for path in paths:
        with path.open(encoding="utf-8") as source:
            for line in source:
                if '"token_usage_record"' not in line:
                    continue
                event = json.loads(line)
                if event["type"] != "token_usage_record":
                    continue
                time = timestamp(event["timestamp"])
                if (start and time < start) or (end and time >= end):
                    continue
                p = event["payload"]
                response = p["response_id"]
                if not response:
                    raise ValueError("응답 식별자 누락")
                if response in seen:
                    continue
                seen.add(response)
                model = p["model"]
                usage = p["usage"]
                fresh = usage["input_tokens"] - usage["cached_input_tokens"]
                if fresh < 0:
                    raise ValueError("캐시 입력이 전체 입력보다 큼")
                counts = groups[model]
                if p["thread_id"] not in sessions[model]:
                    counts["first_uncached"] += fresh
                    sessions[model].add(p["thread_id"])
                counts.update(responses=1, total=usage["total_tokens"], cached=usage["cached_input_tokens"],
                              uncached=fresh, output=usage["output_tokens"],
                              large_inputs=int(usage["input_tokens"] >= 150000))
                times.append(time)
    if not times:
        raise ValueError("선택 범위에 응답별 토큰 기록이 없습니다")
    for name, counts in groups.items():
        counts["threads"] = len(sessions[name])
    return {"models": dict(groups), "first_response": min(times).isoformat(),
            "last_response": max(times).isoformat()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--start", type=timestamp)
    parser.add_argument("--end", type=timestamp)
    options = parser.parse_args()
    try:
        print(json.dumps(summarize(options.logs, options.start, options.end), indent=2))
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
