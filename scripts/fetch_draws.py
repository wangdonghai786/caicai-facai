#!/usr/bin/env python3
"""抓取中国福利彩票官网双色球最近开奖数据，生成 draws.json。

用法：
  python scripts/fetch_draws.py
  python scripts/fetch_draws.py --count 100 --output draws.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import urllib.request
from pathlib import Path

API = (
    "https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/"
    "findDrawNotice?name=ssq&issueCount={count}"
)


def fetch(count: int) -> dict:
    req = urllib.request.Request(
        API.format(count=count),
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Referer": "https://www.cwl.gov.cn/",
            "Accept": "application/json,text/plain,*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8"))


def clean_date(raw: str) -> str:
    # 官方返回形如 2026-12-10(四)
    return re.sub(r"\(.*?\)", "", raw or "").strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--output", default="draws.json")
    args = parser.parse_args()

    payload = fetch(args.count)
    if payload.get("state") != 0 or not isinstance(payload.get("result"), list):
        raise SystemExit(f"官方接口返回异常: {payload.get('message')}")

    draws = []
    for row in payload["result"]:
        red = [x.strip() for x in str(row.get("red", "")).split(",") if x.strip()]
        blue = str(row.get("blue", "")).strip()
        if len(red) != 6 or not blue:
            continue
        draws.append(
            {
                "code": str(row.get("code", "")),
                "date": clean_date(row.get("date", "")),
                "week": str(row.get("week", "")),
                "red": red,
                "blue": blue,
                "sales": row.get("sales", ""),
                "pool": row.get("poolmoney", ""),
                "first": next(
                    (
                        str(g.get("typenum", ""))
                        for g in (row.get("prizegrades") or [])
                        if str(g.get("type")) == "1"
                    ),
                    "",
                ),
            }
        )

    draws.sort(key=lambda x: x["code"], reverse=True)
    out = {
        "updated": dt.date.today().isoformat(),
        "source": "中国福利彩票发行管理中心",
        "sourceUrl": "https://www.cwl.gov.cn/",
        "draws": draws,
    }
    path = Path(args.output)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {path}，共 {len(draws)} 期，最新 {draws[0]['code'] if draws else '-'}")


if __name__ == "__main__":
    main()
