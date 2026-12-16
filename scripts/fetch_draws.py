#!/usr/bin/env python3
"""抓取双色球最近开奖数据，生成 draws.json。

优先使用中国福利彩票官网接口；GitHub Actions 访问官网失败时，
自动回退到 500 彩票网的公开历史开奖页，避免整条更新链路中断。

用法：
  python scripts/fetch_draws.py
  python scripts/fetch_draws.py --count 100 --output draws.json
  python scripts/fetch_draws.py --source fallback   # 单独测试备用源
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import time
import urllib.request
from pathlib import Path

OFFICIAL_API = (
    "https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/"
    "findDrawNotice?name=ssq&issueCount={count}"
)
FALLBACK_API = "https://datachart.500.com/ssq/history/newinc/history.php?limit={count}"
WEEK = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.cwl.gov.cn/",
    "Cache-Control": "no-cache",
}


def _request(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=45) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _fetch_official(count: int) -> list[dict]:
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            payload = json.loads(_request(OFFICIAL_API.format(count=count)))
            if payload.get("state") != 0 or not isinstance(payload.get("result"), list):
                raise ValueError(f"官方接口返回异常: {payload.get('message')}")
            return [_official_row(row) for row in payload["result"] if _official_row(row)]
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"官方接口不可用: {last_error}")


def _official_row(row: dict) -> dict | None:
    red = [x.strip() for x in str(row.get("red", "")).split(",") if x.strip()]
    blue = str(row.get("blue", "")).strip()
    if len(red) != 6 or not blue:
        return None
    return {
        "code": str(row.get("code", "")).strip(),
        "date": _clean_date(row.get("date", "")),
        "week": str(row.get("week", "")).strip(),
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


def _clean_date(raw: str) -> str:
    # 官方返回形如 2026-12-10(四)，备用源是 2026-12-10
    return re.sub(r"\(.*?\)", "", raw or "").strip()


def _normalize_code(raw: str) -> str:
    raw = raw.strip()
    if len(raw) == 5 and raw.isdigit():
        # 500 彩票网显示 26144，即 2026 年第 144 期
        return f"20{raw[:2]}{raw[2:]}"
    return raw


def _week_from_date(date_str: str) -> str:
    try:
        return WEEK[dt.date.fromisoformat(date_str).weekday()]
    except ValueError:
        return ""


def _fetch_fallback(count: int) -> list[dict]:
    page = _request(FALLBACK_API.format(count=count))
    draws: list[dict] = []
    for row_html in re.findall(r'<tr class="t_tr1">(.*?)</tr>', page, re.S):
        # 500 彩票网会在第一列前放 <!--<td>序号</td>--> 注释，先去掉再解析
        row_html = re.sub(r"<!--.*?-->", "", row_html, flags=re.S)
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S)
        values = [
            html.unescape(re.sub(r"<[^>]+>", "", cell)).replace("\xa0", " ").strip()
            for cell in cells
        ]
        if len(values) < 16:
            continue
        code = _normalize_code(values[0])
        red = values[1:7]
        blue = values[7]
        if (
            not code
            or len(red) != 6
            or not blue
            or not all(x.isdigit() and 1 <= int(x) <= 33 for x in red)
            or not blue.isdigit()
            or not 1 <= int(blue) <= 16
        ):
            continue
        date_str = _clean_date(values[15])
        draws.append(
            {
                "code": code,
                "date": date_str,
                "week": _week_from_date(date_str),
                "red": [x.zfill(2) for x in red],
                "blue": blue.zfill(2),
                "sales": values[14],
                "pool": values[9],
                "first": values[10],
            }
        )
    if not draws:
        raise RuntimeError("备用源没有解析到有效开奖数据")
    return draws


def fetch(count: int, source: str = "auto") -> tuple[list[dict], str]:
    if source == "fallback":
        return _fetch_fallback(count), "500彩票网备用源"
    try:
        return _fetch_official(count), "中国福利彩票发行管理中心"
    except Exception as exc:
        if source == "official":
            raise
        print(f"官方接口抓取失败，改用备用源：{exc}")
        return _fetch_fallback(count), "500彩票网备用源"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--output", default="draws.json")
    parser.add_argument("--source", choices=["auto", "official", "fallback"], default="auto")
    args = parser.parse_args()

    draws, source = fetch(args.count, args.source)
    draws.sort(key=lambda x: x["code"], reverse=True)
    # 保持数量上限，避免备用源返回更多行
    draws = draws[: args.count]
    out = {
        "updated": dt.date.today().isoformat(),
        "source": source,
        "sourceUrl": "https://www.cwl.gov.cn/",
        "draws": draws,
    }
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"已写入 {path}，共 {len(draws)} 期，"
        f"最新 {draws[0]['code'] if draws else '-'}，来源 {source}"
    )


if __name__ == "__main__":
    main()
