#!/usr/bin/env python3
"""WFT26 서밋 언론보도 자동 수집.

구글 뉴스·빙 뉴스 RSS에서 행사 관련 기사를 찾아 assets/press/coverage.json 에 쌓는다.
이미 모은 기사는 지우지 않고, 새 기사만 더한다. (press-coverage.html 이 이 파일을 읽음)
표준 라이브러리만 사용.
"""
import email.utils
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

OUT = os.path.join(os.path.dirname(__file__), "..", "..", "assets", "press", "coverage.json")
KST = timezone(timedelta(hours=9))
SINCE = "2026-12-01"
QUERIES = [
    "WFT26 서밋", "WFT26 SUMMIT", "월드푸드테크서밋", "월드푸드테크 서밋",
    "월드푸드테크 써밋", "월드푸드테크 26", "서울푸드테크 선언", "월드푸드테크협의회",
]
# 제목에 이 중 하나는 있어야 행사 기사로 봄
MUST = re.compile(r"월드\s*푸드\s*테크|WFT\s*26|WFT26|서울\s*푸드\s*테크\s*선언|World\s*Food\s*Tech", re.I)
# 6월 킨텍스 ConfEx 등은 제외
EXCLUDE = re.compile(r"컨펙스|ConfEx|킨텍스|KINTEX", re.I)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"


def tkey(outlet, title):
    return re.sub(r"[^0-9a-z가-힣]", "", (outlet + title).lower())


def stage_of(date, title):
    if re.search(r"성료|폐막|막\s*내려|마무리|결산|성황리", title):
        return "wrap"
    if date < "2026-12-15":
        return "pre"
    if date <= "2026-12-16":
        return "open"
    if date == "2026-12-17" or re.search(r"기조연설|세션", title):
        return "day2"
    return "wrap"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def parse_rss(raw, source):
    out = []
    root = ET.fromstring(raw)
    for it in root.iter("item"):
        title = html.unescape((it.findtext("title") or "").strip())
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate") or ""
        outlet = ""
        if source == "google":
            src = it.find("source")
            outlet = (src.text or "").strip() if src is not None else ""
            if outlet and title.endswith(" - " + outlet):
                title = title[: -len(" - " + outlet)].strip()
            elif " - " in title and not outlet:
                title, outlet = title.rsplit(" - ", 1)
        else:  # bing
            for el in it:
                if el.tag.lower().endswith("source"):
                    outlet = (el.text or "").strip()
            q = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
            if "url" in q:
                link = q["url"][0]
        try:
            dt = email.utils.parsedate_to_datetime(pub).astimezone(KST)
            date = dt.strftime("%Y-%m-%d")
        except Exception:
            date = datetime.now(KST).strftime("%Y-%m-%d")
        if not title or not link.startswith("http"):
            continue
        out.append({"title": title[:200], "outlet": (outlet or "기타")[:40], "date": date, "url": link, "via": source})
    return out


def main():
    try:
        with open(OUT, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {"items": []}
    items = data.get("items", [])
    seen = {tkey(a["outlet"], a["title"]): a for a in items}
    added = 0
    changed = False
    errors = []
    for q in QUERIES:
        enc = urllib.parse.quote(q)
        feeds = [
            ("google", f"https://news.google.com/rss/search?q={enc}+after:{SINCE}&hl=ko&gl=KR&ceid=KR:ko"),
            ("bing", f"https://www.bing.com/news/search?q={enc}&format=rss&setlang=ko-KR&cc=KR"),
        ]
        for source, url in feeds:
            try:
                found = parse_rss(get(url), source)
            except Exception as e:  # 한 곳이 막혀도 나머지는 계속
                errors.append(f"{source} {q}: {e}")
                continue
            for a in found:
                if a["date"] < SINCE or not MUST.search(a["title"]) or EXCLUDE.search(a["title"]):
                    continue
                k = tkey(a["outlet"], a["title"])
                old = seen.get(k)
                if old:
                    # 같은 기사를 구글 링크로 먼저 모았는데 빙에서 원문 주소를 찾았으면 원문 주소로 바꿈
                    if "news.google.com" in old["url"] and "news.google.com" not in a["url"]:
                        old["url"] = a["url"]
                        changed = True
                    continue
                a["stage"] = stage_of(a["date"], a["title"])
                a["added"] = datetime.now(KST).isoformat(timespec="minutes")
                a.pop("via", None)
                seen[k] = a
                items.append(a)
                added += 1
    if not added and not changed and os.path.exists(OUT):
        print("새 기사 없음")
        for e in errors:
            print("경고:", e, file=sys.stderr)
        return
    items.sort(key=lambda a: (a["date"], a.get("added", "")), reverse=True)
    data = {
        "updatedAt": datetime.now(KST).isoformat(timespec="minutes"),
        "lastAdded": added,
        "items": items,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"새 기사 {added}건, 전체 {len(items)}건")
    for e in errors:
        print("경고:", e, file=sys.stderr)


if __name__ == "__main__":
    main()
