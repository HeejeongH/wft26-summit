#!/usr/bin/env python3
"""WFT26 서밋 언론보도 자동 수집 (Claude API 웹 검색).

Claude API의 웹 검색 도구로 행사 관련 기사를 찾아 assets/press/coverage.json 에 쌓는다.
- 이미 모은 기사와 press-coverage.html 기본 목록(SEED)은 다시 넣지 않는다.
- Claude가 답한 기사 중 실제 검색 결과에 나온 주소만 받는다(지어낸 주소 차단).
- API 키는 깃허브 저장소 Secrets의 ANTHROPIC_API_KEY 에서 읽는다.
표준 라이브러리만 사용.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
OUT = os.path.join(ROOT, "assets", "press", "coverage.json")
PAGE = os.path.join(ROOT, "press-coverage.html")
KST = timezone(timedelta(hours=9))
MODEL = os.environ.get("COVERAGE_MODEL", "claude-sonnet-5-5")
MAX_SEARCHES = int(os.environ.get("COVERAGE_MAX_SEARCHES", "8"))
STAGES = {"pre", "open", "day2", "wrap"}
EXCLUDE = re.compile(r"컨펙스|ConfEx|킨텍스|KINTEX", re.I)
PORTAL = re.compile(r"news\.nate\.com|msn\.com|news\.naver\.com|v\.daum\.net", re.I)  # 포털 재게재는 원문 매체로만


def tkey(outlet, title):
    return re.sub(r"[^0-9a-z가-힣]", "", (outlet + title).lower())


def norm(u):
    u = re.sub(r"^https?://(www\.|m\.|mobile\.)?", "", str(u or "").strip().lower())
    return u.rstrip("/")


def seed_items():
    """press-coverage.html 의 기본 목록(SEED)에서 (날짜, 매체, 제목, 주소)를 읽음."""
    try:
        s = open(PAGE, encoding="utf-8").read()
    except OSError:
        return []
    rows = re.findall(r'\["(\d{4}-\d{2}-\d{2})","\w+","((?:[^"\\]|\\.)*)","((?:[^"\\]|\\.)*)","(https?://[^"]+)"\]', s)
    return [{"date": d, "outlet": o, "title": t.replace('\\"', '"'), "url": u} for d, o, t, u in rows]


def call_claude(messages, key):
    body = {
        "model": MODEL,
        "max_tokens": 8000,
        "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": MAX_SEARCHES,
                   "user_location": {"type": "approximate", "country": "KR", "timezone": "Asia/Seoul"}}],
        "messages": messages,
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode("utf-8"),
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Claude API 오류 {e.code}: {e.read().decode('utf-8', 'replace')[:500]}")


def build_prompt(known):
    today = datetime.now(KST).strftime("%Y-%m-%d")
    lines = "\n".join(f"- {a['outlet']} | {a['title']}" for a in known)
    return f"""오늘은 {today}입니다. 한국 뉴스 기사를 웹 검색으로 찾아 주세요.

행사: 'WFT26 SUMMIT(월드푸드테크서밋 2026)'. 월드푸드테크협의회·대한상공회의소·서울대학교 공동 주최, 2026년 12월 15일(갈라디너)~17일 서울 JW메리어트호텔, 주제 One World, One FoodTech, '서울푸드테크 선언(문)' 발표.
검색어 예: 월드푸드테크 서밋, 월드푸드테크서밋 2026, WFT26 서밋, 월드푸드테크 26 써밋, 서울푸드테크 선언, 월드푸드테크협의회 서밋 성료.
대상: 2026년 12월 1일 이후 게재된 이 행사 관련 기사 (사전 예고, 개막, 세션, 기조연설, 참석 인사, 성료·폐막·결산, 후속 칼럼·인터뷰). 최근 기사를 먼저 찾아 주세요.
제외: 2026년 6월 킨텍스 'WFT26 ConfEx(컨펙스)' 기사, 2025년 이전 행사 기사, 아래 이미 가진 기사(매체 | 제목).
{lines}

마지막 답은 다음 JSON 배열 하나만 쓰세요. 새 기사가 없으면 [].
[{{"title":"기사 제목","outlet":"매체명(한국어)","date":"YYYY-MM-DD","url":"https://...","stage":"pre|open|day2|wrap"}}]
stage 기준: pre=행사 전 예고(12/15 이전), open=개막·첫날(12/16) 내용, day2=둘째날(12/17) 세션·기조연설, wrap=성료·폐막·결산·후속 보도.
url은 검색 결과에 실제로 나온 기사 원문 주소만 쓰고, 추측한 주소는 넣지 마세요. 포털 재게재(네이트·MSN 등)보다 원문 매체 주소를 쓰세요."""


def run_search(known, key):
    messages = [{"role": "user", "content": build_prompt(known)}]
    result_urls = set()
    text = ""
    for _ in range(4):  # 검색이 길어져 pause_turn 이 오면 이어서 요청
        resp = call_claude(messages, key)
        for b in resp.get("content", []):
            if b.get("type") == "web_search_tool_result" and isinstance(b.get("content"), list):
                for r in b["content"]:
                    if r.get("url"):
                        result_urls.add(norm(r["url"]))
        if resp.get("stop_reason") == "pause_turn":
            messages = messages[:1] + [{"role": "assistant", "content": resp["content"]}]
            continue
        text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
        break
    m = re.search(r"\[[\s\S]*\]", text)
    try:
        arr = json.loads(m.group(0)) if m else []
    except json.JSONDecodeError:
        arr = []
    return [a for a in arr if isinstance(a, dict)], result_urls


def main():
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise SystemExit("ANTHROPIC_API_KEY 가 없습니다. 저장소 Settings > Secrets 에 넣어 주세요.")
    try:
        with open(OUT, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {"items": []}
    items = data.get("items", [])
    known = seed_items() + items
    seen_k = {tkey(a["outlet"], a["title"]) for a in known}
    seen_u = {norm(a["url"]) for a in known}

    arr, result_urls = run_search(known, key)
    now = datetime.now(KST).isoformat(timespec="minutes")
    added = 0
    for r in arr:
        url, title = str(r.get("url", "")).strip(), str(r.get("title", "")).strip()
        outlet = str(r.get("outlet", "")).strip()[:40] or "기타"
        if not url.startswith("http") or not title or EXCLUDE.search(title):
            continue
        if PORTAL.search(url):
            continue
        if norm(url) not in result_urls:  # 검색 결과에 없던 주소는 받지 않음
            print("건너뜀(검색 결과에 없는 주소):", url, file=sys.stderr)
            continue
        k = tkey(outlet, title)
        if k in seen_k or norm(url) in seen_u:
            continue
        date = str(r.get("date", ""))
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            date = datetime.now(KST).strftime("%Y-%m-%d")
        if date < "2026-12-01":
            continue
        stage = r.get("stage") if r.get("stage") in STAGES else "wrap"
        items.append({"title": title[:200], "outlet": outlet, "date": date, "url": url, "stage": stage, "added": now})
        seen_k.add(k)
        seen_u.add(norm(url))
        added += 1

    print(f"Claude 답 {len(arr)}건 · 새 기사 {added}건 · 전체 자동 수집 {len(items)}건")
    if not added and data.get("updatedAt"):
        return
    items.sort(key=lambda a: (a["date"], a.get("added", "")), reverse=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"updatedAt": now, "lastAdded": added, "items": items}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
