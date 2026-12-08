# -*- coding: utf-8 -*-
"""
红果短剧数据分析脚本（独家数据部分）
=================================================================
输入（三份数据）：
  1. ../_vendor/dr/drama-radar-main/data/snapshots/hongguo/*.json
     开源项目 drama-radar 每日采集的红果四个官方榜单快照（2026-10-13 起，含 AI 剧热播榜）
  2. ../_vendor/dr/drama-radar-main/data/catalog/hongguo.json
     上述项目累计的剧集目录（含题材标签、上线日期、集数）
  3. ../_vendor/hg/catalog.json.gz
     hongguo-data 项目发布的红果全库元数据（约 69 万部，含 tags / eps / new_at）
  4. ./raw/boards_2026-12-08.json + details_2026-12-08.json
     本项目脚本 collect_hongguo.py 现抓的四个榜单 TOP100 + 详情

输出：../数据/06_独家数据_红果爬虫/ 下的 D05~D11 CSV

运行： python analyze_hongguo.py
"""

from __future__ import annotations

import csv
import gzip
import json
import statistics as st
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "_vendor"
DR = VENDOR / "dr" / "drama-radar-main"
SNAPS = DR / "data" / "snapshots" / "hongguo"
DRCAT = DR / "data" / "catalog" / "hongguo.json"
FULLCAT = VENDOR / "hg" / "catalog.json.gz"
OUT = ROOT / "数据" / "06_独家数据_红果爬虫"
RAW = OUT / "raw"

BOARD_CN = {"hot": "热播总榜", "real": "真人剧热播榜", "ai": "AI剧热播榜", "comic": "漫剧热播榜"}


def w(path: Path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(header)
        wr.writerows(rows)
    print(f"  写出 {path.name}（{len(rows)} 行）")


def med(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(st.median(xs), 2) if xs else ""


def mean(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(sum(xs) / len(xs), 2) if xs else ""


def main():
    # ---------------------------------------------------------- 读快照
    snaps = {}
    for p in sorted(SNAPS.glob("*.json")):
        d = json.load(open(p, encoding="utf-8"))
        snaps[d["date"]] = d
    dates = sorted(snaps)
    print(f"快照 {len(dates)} 天：{dates[0]} ~ {dates[-1]}")

    drcat = json.load(open(DRCAT, encoding="utf-8"))
    print(f"drama-radar 剧集目录 {len(drcat)} 部")

    # ---------------------------------------------------------- D05 四榜热度时间序列
    rows = []
    for d in dates:
        snap = snaps[d]
        for key, data in (snap.get("boards") or {}).items():
            items = data.get("items") or []
            heats = [x.get("heat") for x in items if x.get("heat")]
            top = items[0] if items else {}
            rows.append([d, key, BOARD_CN.get(key, key), len(items),
                         sum(heats), mean(heats), med(heats),
                         top.get("heat", ""), (snap.get("items", {}).get(top.get("id"), {}) or {}).get("title", "")])
    w(OUT / "D05_四榜每日热度时间序列.csv",
      ["日期", "榜单代码", "榜单", "条目数", "总热度", "平均热度", "中位热度", "榜首热度", "榜首剧名"], rows)

    # ---------------------------------------------------------- D06 AI 榜渗透与结构日序列
    rows = []
    for d in dates:
        snap = snaps[d]
        its = snap.get("items") or {}
        ai = (snap.get("boards") or {}).get("ai", {}).get("items") or []
        real = (snap.get("boards") or {}).get("real", {}).get("items") or []
        hot = (snap.get("boards") or {}).get("hot", {}).get("items") or []
        ai_heat = sum(x.get("heat") or 0 for x in ai)
        real_heat = sum(x.get("heat") or 0 for x in real)
        ai_ids = {x["id"] for x in ai}
        hot_ids = {x["id"] for x in hot}
        real_ids = {x["id"] for x in real}
        # 榜单内交集：AI 榜有几部同时进了总榜 / 真人榜（说明平台把同一部剧归到哪类）
        overlap_hot = len(ai_ids & hot_ids)
        # 上线天数（用 first_visible）
        ages, eps, ratings, favs, likes, rcounts = [], [], [], [], [], []
        for x in ai:
            it = its.get(x["id"]) or {}
            fv = it.get("first_visible")
            if fv:
                try:
                    ages.append((datetime.strptime(d, "%Y-%m-%d") - datetime.strptime(fv, "%Y-%m-%d")).days)
                except ValueError:
                    pass
            eps.append(it.get("episodes"))
            ratings.append(it.get("rating"))
            favs.append(it.get("fav"))
            likes.append(it.get("like"))
            rcounts.append(it.get("rating_count"))
        new7 = sum(1 for a in ages if a <= 7)
        new30 = sum(1 for a in ages if a <= 30)
        rows.append([d, len(ai), ai_heat, real_heat,
                     round(ai_heat / (ai_heat + real_heat) * 100, 2) if (ai_heat + real_heat) else "",
                     ai_heat / max(len(ai), 1),
                     real_heat / max(len(real), 1),
                     overlap_hot, len(ai_ids & real_ids),
                     new7, new30,
                     round(new30 / len(ages) * 100, 1) if ages else "",
                     med(ages), med(eps), mean(ratings), med(favs), med(likes), med(rcounts)])
    w(OUT / "D06_AI短剧榜单结构日序列.csv",
      ["日期", "AI榜条目数", "AI榜总热度", "真人榜总热度", "AI热度占两榜比(%)",
       "AI平均热度", "真人平均热度", "AI榜同时进总榜部数", "AI榜同时进真人榜部数",
       "AI榜上线≤7天部数", "AI榜上线≤30天部数", "AI榜新剧(≤30天)占比(%)",
       "AI榜剧龄中位数(天)", "AI榜集数中位数", "AI榜评分均值", "AI榜收藏中位数", "AI榜点赞中位数", "AI榜评分人数中位数"], rows)

    # ---------------------------------------------------------- 题材结构：AI vs 真人
    def tag_profile(board_key):
        c = Counter()
        ids = set()
        for d in dates[-7:]:  # 用最近 7 天，避免单日波动
            snap = snaps[d]
            for x in (snap.get("boards") or {}).get(board_key, {}).get("items") or []:
                ids.add(x["id"])
        for sid in ids:
            entry = drcat.get(sid) or {}
            tags = entry.get("detail_tags") or entry.get("tags") or []
            for t in tags:
                c[t] += 1
        return c, len(ids)

    ai_tags, ai_n = tag_profile("ai")
    real_tags, real_n = tag_profile("real")
    rows = []
    for tag, cnt in ai_tags.most_common(40):
        r = real_tags.get(tag, 0)
        a_s = cnt / ai_n * 100 if ai_n else 0
        r_s = r / real_n * 100 if real_n else 0
        rows.append([tag, cnt, round(a_s, 1), r, round(r_s, 1),
                     round(a_s / r_s, 2) if r_s else "", ai_n, real_n])
    w(OUT / "D07_AI剧与真人剧题材结构对比.csv",
      ["题材标签", "AI剧出现部数", "AI剧占比(%)", "真人剧出现部数", "真人剧占比(%)",
       "AI/真人偏好倍数", "AI剧样本部数", "真人剧样本部数"], rows)

    # ---------------------------------------------------------- D08 在榜 AI 剧的上线月份
    ai_ids_all = set()
    for d in dates:
        for x in (snaps[d].get("boards") or {}).get("ai", {}).get("items") or []:
            ai_ids_all.add(x["id"])
    by_month = Counter()
    eps_by_month = defaultdict(list)
    for sid in ai_ids_all:
        entry = drcat.get(sid) or {}
        fv = entry.get("first_visible")
        if fv:
            by_month[fv[:7]] += 1
        eps_by_month[fv[:7] if fv else "未知"].append(entry.get("episodes"))
    rows = [[m, n, med(eps_by_month[m])] for m, n in sorted(by_month.items())]
    w(OUT / "D08_登顶AI榜剧集的上线月份分布.csv",
      ["上线月份", "曾登AI榜部数", "集数中位数"], rows)

    # ---------------------------------------------------------- D09 全库月度供给
    print("读全库元数据（约 69 万部，需要十几秒）…")
    with gzip.open(FULLCAT, "rt", encoding="utf-8") as f:
        full = json.load(f)
    print(f"全库 {len(full)} 部")
    m_cnt = Counter()
    m_eps = defaultdict(list)
    m_ai = Counter()
    m_rebirth = Counter()
    tag_by_year = defaultdict(Counter)
    kw = {"AI": ("AI", "人工智能"), "重生": ("重生",), "穿越": ("穿越",),
          "系统": ("系统",), "豪门": ("豪门",), "战神": ("战神",)}
    for d in full:
        na = (d.get("new_at") or "")[:7]
        if not na:
            continue
        m_cnt[na] += 1
        m_eps[na].append(d.get("eps"))
        text = (d.get("title") or "") + (d.get("intro") or "")
        for k, ws in kw.items():
            if any(x in text for x in ws):
                globals().setdefault("_kwc", {}).setdefault(k, Counter())[na] += 1
        tag_by_year[na[:4]].update(d.get("tags") or [])
    rows = []
    for m in sorted(m_cnt):
        eps = [e for e in m_eps[m] if isinstance(e, int) and e > 0]
        kwc = globals().get("_kwc", {})
        rows.append([m, m_cnt[m],
                     len(eps),
                     round(sum(eps) / len(eps), 1) if eps else "",
                     st.median(eps) if eps else "",
                     round(sum(1 for e in eps if e <= 60) / len(eps) * 100, 1) if eps else "",
                     kwc.get("AI", Counter()).get(m, 0),
                     kwc.get("重生", Counter()).get(m, 0),
                     kwc.get("穿越", Counter()).get(m, 0),
                     kwc.get("系统", Counter()).get(m, 0)])
    w(OUT / "D09_红果全库月度新增供给.csv",
      ["月份", "新增剧集数", "有集数记录数", "平均集数", "集数中位数", "集数≤60占比(%)",
       "剧名/简介含AI部数", "含重生部数", "含穿越部数", "含系统部数"], rows)

    # 年度题材 Top15
    rows = []
    for year in sorted(tag_by_year):
        tot = sum(tag_by_year[year].values())
        for tag, cnt in tag_by_year[year].most_common(15):
            rows.append([year, tag, cnt, round(cnt / tot * 100, 2), tot])
    w(OUT / "D09b_红果全库年度题材TOP15.csv",
      ["年份", "题材标签", "出现次数", "占比(%)", "该年标签总数"], rows)

    # ---------------------------------------------------------- D10 AI vs 真人 指标对比（最新快照）
    latest = snaps[dates[-1]]
    its = latest.get("items") or {}

    def collect(board_key):
        out = []
        for x in (latest.get("boards") or {}).get(board_key, {}).get("items") or []:
            it = its.get(x["id"]) or {}
            it = dict(it)
            it.setdefault("heat", x.get("heat"))
            if x.get("heat") and not it.get("heat"):
                it["heat"] = x["heat"]
            if it.get("title"):
                out.append(it)
        return out

    ai = collect("ai")
    real = collect("real")
    comic = collect("comic")
    hot = collect("hot")

    def ages(lst):
        r = []
        for it in lst:
            fv = it.get("first_visible")
            if fv:
                try:
                    r.append((datetime.strptime(dates[-1], "%Y-%m-%d") - datetime.strptime(fv, "%Y-%m-%d")).days)
                except ValueError:
                    pass
        return r

    def block(lst):
        return {
            "样本部数": len(lst),
            "热度中位数": med([x.get("heat") for x in lst]),
            "热度均值": mean([x.get("heat") for x in lst]),
            "收藏中位数": med([x.get("fav") for x in lst]),
            "收藏均值": mean([x.get("fav") for x in lst]),
            "点赞中位数": med([x.get("like") for x in lst]),
            "评分人数中位数": med([x.get("rating_count") for x in lst]),
            "评论数中位数": med([x.get("review_count") for x in lst]),
            "评分中位数": med([x.get("rating") for x in lst]),
            "集数中位数": med([x.get("episodes") for x in lst]),
            "剧龄中位数(天)": med(ages(lst)),
            "收藏/热度比(%)": round(med([x.get("fav") for x in lst]) / med([x.get("heat") for x in lst]) * 100, 2)
            if med([x.get("heat") for x in lst]) else "",
            "有评分记录部数": sum(1 for x in lst if x.get("rating")),
        }

    ba, br, bc = block(ai), block(real), block(comic)
    rows = []
    for k in ba:
        rows.append([k, ba[k], br[k], bc[k]])
    w(OUT / "D10_AI剧与真人剧核心指标对比.csv",
      ["指标", "AI剧热播榜", "真人剧热播榜", "漫剧热播榜"], rows)

    # ---------------------------------------------------------- D11 榜单内四榜交叉
    ids = {k: [x["id"] for x in (latest.get("boards") or {}).get(k, {}).get("items") or []] for k in BOARD_CN}
    rows = []
    for a in BOARD_CN:
        for b in BOARD_CN:
            rows.append([BOARD_CN[a], BOARD_CN[b], len(set(ids[a]) & set(ids[b]))])
    w(OUT / "D11_四榜重合度矩阵.csv", ["榜单A", "榜单B", "重合部数"], rows)

    # ---------------------------------------------------------- D12 今日 AI 榜明细（合并详情）
    det = {}
    dp = RAW / f"details_{dates[-1]}.json"
    if dp.exists():
        det = json.load(open(dp, encoding="utf-8"))
    rows = []
    for x in (latest.get("boards") or {}).get("ai", {}).get("items") or []:
        it = its.get(x["id"]) or {}
        d = det.get(x["id"]) or {}
        fv = d.get("first_visible") or it.get("first_visible") or ""
        age = ""
        if fv:
            try:
                age = (datetime.strptime(dates[-1], "%Y-%m-%d") - datetime.strptime(fv, "%Y-%m-%d")).days
            except ValueError:
                age = ""
        rows.append([x["rank"], x["id"], d.get("title") or it.get("title"),
                     d.get("heat") or x.get("heat"), d.get("fav") or it.get("fav"),
                     d.get("like") or it.get("like"), d.get("rating") or it.get("rating"),
                     d.get("rating_count") or it.get("rating_count"),
                     d.get("review_count") or it.get("review_count"),
                     d.get("episodes") or it.get("episodes"), fv, age,
                     "|".join(d.get("detail_tags") or it.get("tags") or []),
                     d.get("pay_type") if d else "", (d.get("synopsis") or it.get("synopsis") or "")[:80]])
    w(OUT / "D12_今日AI剧热播榜TOP100明细.csv",
      ["排名", "剧集ID", "剧名", "热度", "收藏数", "点赞数", "评分", "评分人数", "评论数",
       "集数", "上线日期", "剧龄(天)", "题材标签", "付费类型", "简介(前80字)"], rows)

    print("\n全部完成。输出目录：", OUT)


if __name__ == "__main__":
    main()
