# -*- coding: utf-8 -*-
"""
红果短剧（hongguoduanju.com）公开榜单 + 剧集详情采集脚本
=================================================================
用途：为正大杯「AI 短剧 U&A 研究」建立自有的平台侧观测数据。

采集范围（全部为官网对普通访客公开的页面，不涉及登录、不下载视频、不采集评论正文）：
  1. 四个官方榜单各前 100 名：热播总榜 / 真人剧热播榜 / AI剧热播榜 / 漫剧热播榜
     URL: https://hongguoduanju.com/rank/{hot-drama, hot-real-drama, hot-ai-drama, hot-comic-drama}
  2. 榜单内每部剧的详情页：精确热度、收藏数、点赞数、评分、评分人数、评论数、集数、上线日期、题材标签
     URL: https://hongguoduanju.com/detail?series_id=<id>

爬虫礼仪：
  - User-Agent 如实说明身份（校园调研用途）；
  - 相邻请求间隔 >= 1 秒，单日只跑 1 次；
  - 只取公开字段，不绕验证码、不伪造来源。

输出：
  数据/06_独家数据_红果爬虫/raw/boards_YYYY-MM-DD.json    四个榜单原始条目
  数据/06_独家数据_红果爬虫/raw/details_YYYY-MM-DD.json   每部剧详情原始字典
  数据/06_独家数据_红果爬虫/raw/collect_YYYY-MM-DD.log    采集日志
  数据/06_独家数据_红果爬虫/D01~D04_*_TOP100_*.csv        四个榜单成品表（含详情字段）

运行：
  python collect_hongguo.py                  # 抓榜单 + 详情（详情按 AI→漫剧→真人→总榜 顺序）
  python collect_hongguo.py --boards-only    # 只抓榜单
  python collect_hongguo.py --detail-limit 100
"""

from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://hongguoduanju.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 "
      "drama-research/1.0 (undergraduate research project)")
TZ = timezone(timedelta(hours=8))
INTERVAL = 1.0

BOARDS = {
    "hot":   ("hot-drama",       "热播总榜"),
    "real":  ("hot-real-drama",  "真人剧热播榜"),
    "ai":    ("hot-ai-drama",    "AI剧热播榜"),
    "comic": ("hot-comic-drama", "漫剧热播榜"),
}

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "数据" / "06_独家数据_红果爬虫"
RAW = OUT / "raw"

_last = [0.0]


def get(url: str, retry: int = 2) -> str:
    """GET，带节流与重试。"""
    for attempt in range(1, retry + 1):
        wait = INTERVAL - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8", "ignore")
            _last[0] = time.time()
            return body
        except urllib.error.HTTPError as exc:
            _last[0] = time.time()
            if exc.code == 404 or attempt == retry:
                raise
            time.sleep(2 * attempt)
        except Exception:
            _last[0] = time.time()
            if attempt == retry:
                raise
            time.sleep(2 * attempt)
    raise RuntimeError("unreachable")


# ---------------------------------------------------------------- 数值/日期清洗
def _num(text: str):
    """'1.2亿' / '345.6万' / '1234' -> int"""
    if text is None:
        return None
    t = str(text).replace(",", "").strip()
    mult = 1
    if t.endswith("亿"):
        mult, t = 100_000_000, t[:-1]
    elif t.endswith("万"):
        mult, t = 10_000, t[:-1]
    try:
        return int(round(float(t) * mult))
    except ValueError:
        return None


def _int(v):
    if v is None or v == "":
        return None
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _float(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _date(v):
    """first_visible_time 有毫秒时间戳 / 秒时间戳 / 字符串三种形态"""
    if v is None or v == "":
        return None
    s = str(v).strip()
    if s.isdigit():
        n = int(s)
        if n > 10 ** 12:
            n //= 1000
        try:
            return datetime.fromtimestamp(n, TZ).strftime("%Y-%m-%d")
        except (OSError, ValueError, OverflowError):
            return None
    if len(s) >= 10 and s[:4].isdigit():
        return s[:10]
    return None


# ---------------------------------------------------------------- 榜单解析
_VOID = {"img", "source", "br", "hr", "input", "meta", "link", "wbr", "area", "base",
         "col", "embed", "param", "track"}
_TEXT_ROLES = {"title", "badge", "metrics", "eng_li", "category", "desc", "page_link"}


class _RankParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.pages = set()
        self.board_label = None
        self._regions = []
        self._item = None
        self._item_text = []

    def _has(self, role):
        return any(r[1] == role for r in self._regions)

    def _role_for(self, tag, a):
        label = a.get("aria-label") or ""
        cls = a.get("class") or ""
        if tag == "nav" and "分页" in label:
            return "pagination"
        if tag in ("a", "span") and self._has("pagination"):
            return "page_link"
        if tag == "ol" and label and self._item is None:
            return "list"
        if tag == "article" and (a.get("aria-labelledby") or "").startswith("rank-title-"):
            return "article"
        if self._item is None:
            return None
        if (a.get("id") or "").startswith("rank-title-"):
            return "title"
        if tag == "span" and "badge-number" in cls:
            return "badge"
        if tag == "p" and "metrics" in cls:
            return "metrics"
        if tag == "ul" and ("互动" in label or "engagement" in cls):
            return "engagement"
        if tag == "li" and self._has("engagement"):
            return "eng_li"
        if tag == "p" and "categor" in cls:
            return "categories"
        if tag == "span" and self._has("categories"):
            return "category"
        if tag == "p" and "description" in cls:
            return "desc"
        if tag == "div" and "episode" in cls:
            return "episodes"
        if tag == "a" and "cover" in cls:
            return "cover"
        return None

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag in _VOID:
            if tag == "img" and self._item is not None and self._has("cover"):
                self._item.setdefault("cover", a.get("src") or None)
            return
        for region in self._regions:
            if region[0] == tag:
                region[2] += 1
        role = self._role_for(tag, a)
        if not role:
            return
        self._regions.append([tag, role, 1, [], a])
        if role == "list" and not self.board_label:
            self.board_label = a.get("aria-label")
        elif role == "article":
            self._item = {"id": a["aria-labelledby"][len("rank-title-"):], "tags": [], "status_tags": []}
            self._item_text = []

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        closing = []
        for region in self._regions:
            if region[0] == tag:
                region[2] -= 1
                if region[2] == 0:
                    closing.append(region)
        for region in reversed(closing):
            self._regions.remove(region)
            self._close(region)

    def handle_data(self, data):
        if self._has("episodes"):
            return
        if self._item is not None:
            self._item_text.append(data)
        for region in reversed(self._regions):
            if region[1] in _TEXT_ROLES:
                region[3].append(data)
                return

    def _close(self, region):
        _tag, role, _depth, parts, attrs = region
        text = " ".join("".join(parts).split())
        item = self._item
        if role == "page_link":
            if text.isdigit():
                self.pages.add(int(text))
            return
        if role == "article":
            if item is not None:
                self._finish(item)
            self._item = None
            return
        if item is None:
            return
        if role == "title":
            item["title"] = text
        elif role == "badge" and text.isdigit():
            item["rank"] = int(text)
        elif role == "metrics":
            i = text.find("热度")
            if i > 0:
                item["heat"] = _num(text[:i].strip())
        elif role == "eng_li":
            if "评分" in text:
                item["rating"] = _float(text.split("评分")[1].strip().split()[0])
            elif "收藏" in text:
                item["fav"] = _num(text.split("收藏")[0])
            elif "点赞" in text:
                item["like"] = _num(text.split("点赞")[0])
            elif text and not any(ch.isdigit() for ch in text):
                item["status_tags"].append(text)
        elif role == "category" and text:
            item["tags"].append(text)
        elif role == "desc":
            item["synopsis"] = text

    def _finish(self, item):
        full = " ".join("".join(self._item_text).split())
        if item.get("heat") is None:
            i = full.find("热度")
            if i > 0:
                item["heat"] = _num(full[max(0, i - 12):i])
        if item.get("fav") is None and "收藏" in full:
            item["fav"] = _num(full.split("收藏")[0][-12:])
        if item.get("like") is None and "点赞" in full:
            item["like"] = _num(full.split("点赞")[0][-12:])
        if item.get("rating") is None and "评分" in full:
            item["rating"] = _float(full.split("评分")[1].strip().split()[0])
        if item.get("title"):
            self.items.append(item)


def parse_rank(html: str):
    p = _RankParser()
    p.feed(html)
    p.close()
    if not p.items:
        raise ValueError("榜单页没有解析到条目，页面结构可能变了")
    return {"label": p.board_label, "items": p.items, "pages": max(p.pages) if p.pages else 1}


# ---------------------------------------------------------------- 详情解析
def parse_router_data(html: str) -> dict:
    marker = "_ROUTER_DATA"
    start = html.find(marker)
    eq = html.find("=", start)
    brace = html.find("{", eq)
    if start < 0 or eq < 0 or brace < 0:
        raise ValueError("页面里没有 _ROUTER_DATA")
    obj, _ = json.JSONDecoder().raw_decode(html[brace:])
    return obj.get("loaderData") or {}


def parse_detail(html: str) -> dict:
    loader = parse_router_data(html)
    page = None
    for name, value in loader.items():
        if name.startswith("detail") and isinstance(value, dict) and "seriesDetail" in value:
            page = value
            break
    if page is None:
        raise ValueError("_ROUTER_DATA 里没有 detail*.seriesDetail")
    d = page.get("seriesDetail") or {}
    s = page.get("seriesSocialInfo") or {}
    if not d.get("series_id"):
        raise ValueError("详情页没有 series_id（可能已下架）")
    cast = []
    for key in ("celebrities", "series_celebrities", "actors"):
        for p in d.get(key) or []:
            if isinstance(p, dict):
                nm = p.get("name") or p.get("nickname") or p.get("celebrity_name")
                if nm:
                    cast.append(str(nm))
    return {
        "id": str(d["series_id"]),
        "title": d.get("series_name"),
        "episodes": _int(d.get("episode_cnt")),
        "first_visible": _date(d.get("first_visible_time")),
        "detail_tags": d.get("tags") or [],
        "pay_type": _int(d.get("pay_type")),
        "series_status": _int((d.get("series_episode_info") or {}).get("series_status")),
        "heat": _int((s.get("hot_score_data") or {}).get("score")),
        "fav": _int(s.get("series_favorite_count")),
        "like": _int(s.get("series_like_count")),
        "rating": _float(s.get("rating")),
        "rating_count": _int(s.get("rating_count")),
        "review_count": _int((s.get("reviews") or {}).get("total_count")),
        "cast": "、".join(cast),
        "synopsis": d.get("series_intro"),
        "cover": d.get("series_cover"),
    }


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now(TZ).strftime("%Y-%m-%d"))
    ap.add_argument("--boards-only", action="store_true")
    ap.add_argument("--max-pages", type=int, default=5)
    ap.add_argument("--detail-limit", type=int, default=0)
    args = ap.parse_args()

    RAW.mkdir(parents=True, exist_ok=True)
    logf = open(RAW / f"collect_{args.date}.log", "a", encoding="utf-8")

    def note(msg):
        line = f"[{datetime.now(TZ).strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    boards, entries = {}, {}
    for key, (slug, label) in BOARDS.items():
        got, page, total = {}, 1, 1
        while page <= min(total, args.max_pages):
            url = f"{BASE}/rank/{slug}" + (f"?page={page}" if page > 1 else "")
            parsed = parse_rank(get(url))
            total = parsed["pages"] or 1
            for i, it in enumerate(parsed["items"]):
                it.setdefault("rank", len(got) + i + 1)
                got.setdefault(it["id"], it)
            page += 1
        ranked = sorted(got.values(), key=lambda x: x["rank"])
        boards[key] = {"label": label, "slug": slug, "items": [
            {"id": x["id"], "rank": x["rank"], "title": x.get("title"), "heat": x.get("heat"),
             "fav": x.get("fav"), "like": x.get("like"), "rating": x.get("rating"),
             "tags": x.get("tags"), "status_tags": x.get("status_tags"),
             "synopsis": x.get("synopsis"), "cover": x.get("cover")} for x in ranked]}
        for x in ranked:
            entries.setdefault(x["id"], x)
        note(f"{label}: {len(ranked)} 部")

    json.dump({"date": args.date, "fetched_at": datetime.now(TZ).isoformat(), "boards": boards},
              open(RAW / f"boards_{args.date}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    note(f"榜单已存，去重 {len(entries)} 部")

    details = {}
    detail_path = RAW / f"details_{args.date}.json"
    if not args.boards_only:
        ordered = []
        for key in ("ai", "comic", "real", "hot"):
            for it in boards[key]["items"]:
                if it["id"] not in ordered:
                    ordered.append(it["id"])
        ids = ordered[:args.detail_limit] if args.detail_limit else ordered
        note(f"开始抓详情：{len(ids)} 部（间隔 {INTERVAL}s，顺序 AI→漫剧→真人→总榜）")
        for i, sid in enumerate(ids, 1):
            try:
                details[sid] = parse_detail(get(f"{BASE}/detail?series_id={sid}"))
            except urllib.error.HTTPError as exc:
                note(f"[{i}/{len(ids)}] {sid} HTTP {exc.code}")
            except Exception as exc:
                note(f"[{i}/{len(ids)}] {sid} 失败：{type(exc).__name__} {exc}")
            if i % 10 == 0:
                note(f"进度 {i}/{len(ids)}")
                json.dump(details, open(detail_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        json.dump(details, open(detail_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        note(f"详情完成：{len(details)}/{len(ids)} 部")

    # ---- 合并成可读 CSV
    header = ["board", "board_label", "rank", "drama_id", "title", "heat", "fav", "like",
              "rating", "rating_count", "review_count", "episodes", "first_visible",
              "days_online", "tags", "status_tags", "pay_type", "cast", "synopsis"]
    today = datetime.strptime(args.date, "%Y-%m-%d")
    for key, data in boards.items():
        fname = {"hot": "D01_热播总榜", "real": "D02_真人剧热播榜",
                 "ai": "D03_AI剧热播榜", "comic": "D04_漫剧热播榜"}[key]
        path = OUT / f"{fname}_TOP100_{args.date}.csv"
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            wr = csv.writer(f)
            wr.writerow(header)
            for it in data["items"]:
                d = details.get(it["id"], {})
                fv = d.get("first_visible") or ""
                days = ""
                if fv:
                    try:
                        days = (today - datetime.strptime(fv, "%Y-%m-%d")).days
                    except ValueError:
                        days = ""
                wr.writerow([key, data["label"], it["rank"], it["id"],
                             d.get("title") or it.get("title"),
                             d.get("heat") or it.get("heat"),
                             d.get("fav") or it.get("fav"),
                             d.get("like") or it.get("like"),
                             d.get("rating") or it.get("rating"),
                             d.get("rating_count") or "",
                             d.get("review_count") or "",
                             d.get("episodes") or "",
                             fv, days,
                             "|".join(d.get("detail_tags") or it.get("tags") or []),
                             "|".join(it.get("status_tags") or []),
                             d.get("pay_type") if d else "",
                             d.get("cast") or "",
                             (d.get("synopsis") or it.get("synopsis") or "")])
        note(f"写出 {path.name}")
    logf.close()


if __name__ == "__main__":
    main()
