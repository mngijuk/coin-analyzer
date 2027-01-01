#!/usr/bin/env python3
"""코인 뉴스·일정 수집기 (GitHub Actions에서 주기 실행, 표준 라이브러리만 사용).

공개 RSS와 거래소 공식 공지 API에서 '제목·링크·시각'만 모아 latest.json 하나로 만든다.
한 곳이 막혀도 나머지는 계속 수집하고, 실패한 곳은 sources에 그대로 적어 사이트에 보여준다.

  python3 news/collect.py --events news/events.json --prev prev.json --out latest.json
"""
import argparse, datetime as dt, hashlib, html, json, os, re, sys, time
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

KST = dt.timezone(dt.timedelta(hours=9))
UTC = dt.timezone.utc
DAY = 86400_000
KEEP_NEWS_DAYS, MAX_NEWS, KEEP_PAST_EVENT_DAYS = 14, 900, 62

# 심볼: 제목에서 찾을 이름들. 심볼 자체는 아래 AMBIG가 아니면 대문자 단어로도 찾는다.
COINS = {
 "BTC": ["비트코인", "bitcoin"], "ETH": ["이더리움", "ethereum"], "XRP": ["리플", "엑스알피", "ripple"],
 "SOL": ["솔라나", "solana"], "DOGE": ["도지코인", "dogecoin"], "PEPE": ["페페", "pepe"],
 "SHIB": ["시바이누", "시바 이누", "shiba inu"], "BNB": ["비앤비", "바이낸스코인", "bnb chain"], "ADA": ["에이다", "카르다노", "cardano"],
 "TRX": ["트론", "tron"], "LINK": ["체인링크", "chainlink"], "AVAX": ["아발란체", "avalanche"], "SUI": ["수이"],
 "TON": ["톤코인", "toncoin"], "DOT": ["폴카닷", "polkadot"], "LTC": ["라이트코인", "litecoin"], "BCH": ["비트코인캐시", "비트코인 캐시", "bitcoin cash"],
 "XLM": ["스텔라루멘", "스텔라", "stellar"], "HBAR": ["헤데라", "hedera"], "NEAR": ["니어프로토콜", "near protocol"], "APT": ["앱토스", "aptos"],
 "ARB": ["아비트럼", "arbitrum"], "OP": ["옵티미즘"], "UNI": ["유니스왑", "uniswap"], "AAVE": ["에이브", "aave"], "ONDO": ["온도파이낸스", "온도 파이낸스", "ondo finance"],
 "ENA": ["에테나", "ethena"], "WLD": ["월드코인", "worldcoin"], "TAO": ["비트텐서", "bittensor"], "HYPE": ["하이퍼리퀴드", "hyperliquid"],
 "BONK": ["봉크", "bonk"], "WIF": ["도그위프햇", "dogwifhat"], "TRUMP": ["오피셜트럼프", "오피셜 트럼프", "official trump"], "FLOKI": ["플로키", "floki"],
 "ETC": ["이더리움클래식", "이더리움 클래식", "ethereum classic"], "ATOM": ["코스모스", "cosmos"], "FIL": ["파일코인", "filecoin"], "STRK": ["스타크넷", "starknet"],
 "SEI": ["세이"], "INJ": ["인젝티브", "injective"], "XMR": ["모네로", "monero"], "ZEC": ["지캐시", "zcash"], "ALGO": ["알고랜드", "algorand"],
 "CRO": ["크로노스", "cronos"], "JUP": ["주피터", "jupiter exchange"], "ZRO": ["레이어제로", "layerzero"], "PUMP": ["펌프펀", "pump.fun"],
}
AMBIG = {"LINK", "NEAR", "OP", "TON", "TRUMP", "HYPE", "PUMP", "DOT", "UNI", "SEI", "ATOM", "APT", "TAO", "SUI", "ETC", "JUP"}  # 일반 단어와 헷갈리는 심볼: ($X), (X), XUSDT 꼴만 인정
LOOSE_KO = {"페페", "세이", "수이", "트론", "스텔라", "주피터", "리플", "봉크", "톤코인"}  # 앞뒤에 한글이 더 붙으면 다른 말일 수 있음
NOT_COIN = {"ETF", "ETP", "SEC", "FED", "CPI", "FOMC", "GDP", "USD", "USDT", "USDC", "KRW", "NFT", "AI", "US", "UK", "EU", "CEO", "API", "DEX", "CEX", "OKX", "IPO",
            "RWA", "TVL", "ATH", "DAO", "DEFI", "L1", "L2", "UTC", "KST", "CFTC", "NFP", "PPI", "PCE", "FTX", "ICO", "IEO", "TGE", "APR", "APY", "VIP", "P2P", "KYC", "AML", "EVM", "FSC", "FSS", "FIU", "BOJ", "ECB", "IMF", "MOU", "PMI", "STO", "CBDC", "ISA", "ESG", "LLM", "GPU", "DOJ", "BIS", "FDIC", "OCC", "CME", "NYSE"}

CATS = [  # 위에서부터 먼저 맞는 것
 ("delist", 3, r"상장\s?폐지|상폐|거래\s?지원.{0,14}종료|거래\s?종료|유의\s?종목|투자\s?유의|delist|suspend(s|ing)? trading|trading suspension|monitoring tag|removal of (spot|trading)|cease trading"),
 ("etf", 3, r"\bETFs?\b|\bETPs?\b|상장지수|이티에프"),
 ("hack", 3, r"해킹|탈취|정보\s?유출|exploit|hack(ed|er|s)?\b|drain(ed)?|stolen|보안\s?사고"),
 ("list", 3, r"신규\s?상장|디지털\s?자산\s?추가|원화\s?마켓\s?추가|마켓\s?추가|거래\s?지원(?!.{0,14}종료)|현물\s?(거래|상장)|\blists?\b|listing|will list|to list|new spot|spot trading|trading pair|상장"),
 ("unlock", 2, r"락업\s?해제|물량\s?해제|언락|에스크로|token unlock|unlocks?\b|escrow"),
 ("upgrade", 2, r"업그레이드|하드포크|메인넷|hard fork|upgrade|mainnet|testnet"),
 ("partner", 2, r"협업|제휴|파트너|협약|MOU|손잡|맞손|partner|collaborat|teams? up|integrat|acquire|acquisition|인수|도입|채택|adopt"),
 ("macro", 2, r"FOMC|연준|금리|소비자물가|고용지표|비농업|파월|\bCPI\b|\bPPI\b|\bPCE\b|\bFed\b|federal reserve|interest rate|rate (cut|hike)|nonfarm|payroll"),
 ("reg", 2, r"규제|법안|소송|금융위|금감원|국회|과세|제재|\bSEC\b|CFTC|lawsuit|regulat|senate|congress|\bbill\b|\bAct\b|ban(s|ned)?\b|sanction"),
]
CATS = [(c, i, re.compile(p, re.I)) for c, i, p in CATS]
SCHEDULABLE = {"delist", "list", "etf", "unlock", "upgrade"}
PRICEY = re.compile(r"전망|예측|시세|급등|급락|목표가|브리핑|시황|유입|유출|inflow|outflow|price prediction|forecast|price analysis|rally", re.I)

GN_COINS = ["BTC", "ETH", "XRP", "SOL", "DOGE", "PEPE", "SHIB", "ADA", "SUI", "LINK"]


def log(level, msg):
    print(f"::{level}::{msg}" if os.environ.get("GITHUB_ACTIONS") else f"[{level}] {msg}")


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; coin-news-reader/1.0)", "Accept": "*/*", "Accept-Language": "ko,en;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(4_000_000)
    except urllib.error.HTTPError as e:
        raise ValueError(f"HTTP {e.code} " + clean(e.read(300).decode("utf-8", "replace"))[:60]) from None


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s or "")))).strip()


def safe_url(u):
    u = (u or "").strip()
    return u if re.match(r"https?://[^\s\"'<>]+$", u) else ""


def coins_of(title, exchange=False):
    found, low = [], title.lower()
    work = low
    # 긴 이름부터 찾고 지운다: '이더리움 클래식'이 ETH로, '비트코인캐시'가 BTC로 잡히지 않게
    for name, sym in sorted(((n.lower(), s) for s, ns in COINS.items() for n in ns), key=lambda p: -len(p[0])):
        if re.match(r"[a-z]", name):
            pat = rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])"
        elif name in LOOSE_KO:
            pat = rf"(?<![가-힣]){re.escape(name)}(?!(?![은는이가을를의와과도에로만])[가-힣])"
        else:
            pat = re.escape(name)
        if re.search(pat, work):
            work = re.sub(pat, " ", work)
            found.append(sym)
    for s in COINS:
        if s not in AMBIG and re.search(rf"(?<![A-Za-z0-9]){s}(?![A-Za-z0-9])", title):
            found.append(s)
    for m in re.findall(r"\(([A-Z0-9]{2,12})\)|\$([A-Z]{2,10})\b|\b([A-Z0-9]{2,12}?)[-_/]?USD[TC]\b", title):
        s = next(x for x in m if x)
        if exchange or s in COINS or re.search(rf"[가-힣]\({re.escape(s)}\)", title):  # '페치(FET)'
            found.append(re.sub(r"^1000+", "", s))
    if exchange:  # 거래소 공지 제목은 심볼 나열이 흔하다: "Delisting of ABC, DEF and GHI"
        m = re.search(r"(?:delist(?:ing)?|list(?:ing)?|launch|remove)\s+(?:of\s+)?((?:[A-Z0-9]{2,10}(?:,\s*|\s+and\s+|\s*&\s*)?)+)", title, re.I)
        if m:
            found += [re.sub(r"^1000+|(?<=.)USD[TC]$", "", x) for x in re.findall(r"\b[A-Z0-9]{2,10}\b", m.group(1)) if not x.isdigit()]
    return [s for s in dict.fromkeys(found) if s and s not in NOT_COIN and not s.isdigit()][:8]


def classify(title):
    for c, imp, rx in CATS:
        if rx.search(title):
            return c, imp
    return "market", 1


MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def future_date(title, pub_ms):
    """제목에 적힌 앞으로의 날짜. 지난 날짜거나 애매하면 None."""
    pub = dt.datetime.fromtimestamp(pub_ms / 1000, KST).date()
    y = mo = d = None
    if m := re.search(r"\b(20\d\d)[-./](\d{1,2})[-./](\d{1,2})\b", title):
        y, mo, d = map(int, m.groups())
    elif m := re.search(r"(20\d\d)년\s*(\d{1,2})월\s*(\d{1,2})일", title):
        y, mo, d = map(int, m.groups())
    elif m := re.search(r"(?<!\d)(\d{1,2})월\s*(\d{1,2})일", title):
        mo, d = map(int, m.groups())
    elif m := re.search(r"\((\d{1,2})/(\d{1,2})(?:\s|\))", title):
        mo, d = map(int, m.groups())
    elif m := re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s*(20\d\d))?", title, re.I):
        mo, d, y = MON[m.group(1).lower()], int(m.group(2)), int(m.group(3)) if m.group(3) else None
    if not mo:
        return None
    try:
        if y is None:
            y = pub.year
            if dt.date(y, mo, d) < pub - dt.timedelta(days=180):
                y += 1
        day = dt.date(y, mo, d)
    except ValueError:
        return None
    return day.isoformat() if 0 <= (day - pub).days <= 180 else None


def hhmm(title):
    if m := re.search(r"(오전|오후)\s*(\d{1,2})시(?:\s*(\d{1,2})분)?", title):
        return f"{int(m.group(2)) % 12 + (12 if m.group(1) == '오후' else 0):02d}:{int(m.group(3) or 0):02d}"
    m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", title)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def item(t, title, url, src, lang, exchange=False, hint=()):
    title, url = clean(title)[:220], safe_url(url)
    if not title or not url or not t:
        return None
    cat, imp = classify(title)
    if PRICEY.search(title) and cat not in ("delist", "hack"):
        imp = 1
    coins = coins_of(title, exchange)
    for h in hint:
        if h not in coins and any(n.lower() in title.lower() for n in COINS.get(h, [])):
            coins.append(h)
    return {"id": hashlib.sha1((re.sub(r"\W+", "", title.lower()) or url).encode()).hexdigest()[:12], "t": int(t), "title": title, "url": url,
            "src": src, "lang": lang, "coins": coins, "cat": cat, "imp": imp, **({"x": 1} if exchange else {})}


# ---------- 수집원 ----------
def rss(url, src, lang, hint=(), gnews=False):
    raw = get(url)
    if b"<!ENTITY" in raw[:5000]:
        raise ValueError("허용하지 않는 XML")
    out = []
    for it in ET.fromstring(raw.strip()).iter("item"):
        title, link, when = it.findtext("title") or "", it.findtext("link") or "", it.findtext("pubDate") or ""
        name = src
        if gnews:
            name = clean(it.findtext("source") or "") or src
            title = re.sub(r"\s+-\s+[^-]{1,40}$", "", clean(title))
        try:
            d = parsedate_to_datetime(when)
        except Exception:
            try:
                d = dt.datetime.fromisoformat(when.strip())  # 인베스팅닷컴은 '2027-01-01 03:04:05' (UTC)
            except Exception:
                continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=UTC)
        out.append(item(d.timestamp() * 1000, title, link, name, lang, hint=hint))
    if not out:
        raise ValueError("기사 0건")
    return [x for x in out if x]


def gnews(q, src, hint=()):
    u = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": q + " when:3d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
    return rss(u, src, "ko", hint, gnews=True)[:25]


def google_coins():
    out, err = [], None
    for c in GN_COINS:
        try:
            out += gnews(f'"{COINS[c][0]}" 코인', "구글뉴스", (c,))
        except Exception as e:
            err = e
        time.sleep(0.6)
    if not out:
        raise err or ValueError("기사 0건")
    return out


def google_events():
    out, err = [], None
    for q in ("업비트 거래지원 종료", "빗썸 거래지원 종료", "업비트 신규 상장", "빗썸 신규 상장", "가상자산 현물 ETF", "바이낸스 상장폐지", "코인 협업 파트너십"):
        try:
            out += gnews(q, "구글뉴스")
        except Exception as e:
            err = e
        time.sleep(0.6)
    if not out:
        raise err or ValueError("기사 0건")
    return out


def okx():
    base, out = "https://www.okx.com/api/v5/support/", []
    types = [t["annType"] for t in json.loads(get(base + "announcement-types")).get("data", [])]
    want = [t for t in types if re.search(r"listing", t)]
    if not want:
        raise ValueError("공지 종류 " + ",".join(types)[:200])
    for typ in want[:3]:
        for g in json.loads(get(f"{base}announcements?annType={typ}")).get("data", []):
            for a in g.get("details", []):
                out.append(item(int(a["pTime"]), a["title"], a["url"], "OKX 공지", "en", True))
    return [x for x in out if x]


def bitget():
    out = []
    for typ in ("coin_listings", "symbol_delisting"):
        j = json.loads(get(f"https://api.bitget.com/api/v2/public/annoucements?language=en_US&annType={typ}"))  # 경로 철자는 공식 그대로
        rows = j.get("data") or []
        if isinstance(rows, dict):
            rows = next((v for v in rows.values() if isinstance(v, list)), None)
        if rows is None or (rows and not isinstance(rows[0], dict)):
            raise ValueError("응답 형식 " + json.dumps(j)[:200])
        for a in rows:
            if "cTime" not in a:
                raise ValueError("응답 항목 " + json.dumps(a)[:180])
            out.append(item(int(a["cTime"]), a["annTitle"], a["annUrl"], "Bitget 공지", "en", True))
    return [x for x in out if x]


def bithumb():
    out = []
    for a in json.loads(get("https://api.bithumb.com/v1/notices?count=20")):
        d = dt.datetime.fromisoformat(a["published_at"]).replace(tzinfo=KST)
        x = item(d.timestamp() * 1000, a["title"], a["pc_url"], "빗썸 공지", "ko", True)
        if x and x["cat"] != "market":
            out.append(x)
    return out


def macro_week(events_out):
    """이번 주 미국 주요 지표(영향도 높음)만 일정으로."""
    ko = [("FOMC Meeting Minutes", "미국 FOMC 의사록 공개"), ("FOMC Press", "미국 연준 의장 기자회견"), ("FOMC", "미국 FOMC"), ("Federal Funds", "미국 기준금리 결정"), ("Core CPI", "미국 근원 소비자물가(CPI)"), ("CPI", "미국 소비자물가(CPI)"), ("Non-Farm", "미국 비농업 고용"), ("Unemployment Rate", "미국 실업률"),
          ("Core PPI", "미국 근원 생산자물가(PPI)"), ("PPI", "미국 생산자물가(PPI)"), ("PCE", "미국 PCE 물가"), ("GDP", "미국 GDP"), ("Retail Sales", "미국 소매판매"), ("ISM", "미국 ISM 지수"),
          ("Unemployment Claims", "미국 신규 실업수당 청구"), ("JOLTS", "미국 구인건수(JOLTS)"), ("ADP", "미국 ADP 민간고용"), ("Powell", "파월 발언"), ("Consumer Confidence", "미국 소비자신뢰지수")]
    n = 0
    for a in json.loads(get("https://nfs.faireconomy.media/ff_calendar_thisweek.json")):
        if a.get("country") != "USD" or a.get("impact") != "High":
            continue
        t = dt.datetime.fromisoformat(a["date"]).astimezone(KST)
        name = next((k for p, k in ko if p.lower() in a["title"].lower()), None)
        extra = " · ".join(f"{k} {clean(str(a[f]))}" for f, k in (("forecast", "예상"), ("previous", "이전")) if a.get(f))
        events_out.append({"d": t.date().isoformat(), "tm": t.strftime("%H:%M"), "title": name or ("미국 " + clean(a["title"])), "note": extra, "coins": [], "cat": "macro", "imp": 3,
                           "src": "ForexFactory 경제 캘린더", "url": "https://www.forexfactory.com/calendar", "auto": 1})
        n += 1
    return n


SOURCES = [
 ("investing", "인베스팅닷컴", lambda: rss("https://kr.investing.com/rss/news_301.rss", "인베스팅닷컴", "ko")),
 ("blockmedia", "블록미디어", lambda: rss("https://www.blockmedia.co.kr/feed", "블록미디어", "ko")),
 ("gcoin", "구글뉴스 (코인별)", google_coins),
 ("gevent", "구글뉴스 (상장·상폐·ETF)", google_events),
 ("cointelegraph", "Cointelegraph", lambda: rss("https://cointelegraph.com/rss", "Cointelegraph", "en")),
 ("decrypt", "Decrypt", lambda: rss("https://decrypt.co/feed", "Decrypt", "en")),
 ("bithumb", "빗썸 공지", bithumb),
 ("okx", "OKX 공지", okx),
 ("bitget", "Bitget 공지", bitget),
]


def ekey(e):
    return (e["d"], e["cat"], ",".join(sorted(e["coins"])) or e["title"])


def build(curated, prev, fetched, macro, sources, now):
    news = {}
    for x in (prev.get("news") or []) + fetched:
        o = news.get(x["id"])
        if o:  # 같은 기사: 먼저 나온 시각 유지, 코인 태그는 합침
            x = {**x, "t": min(o["t"], x["t"]), "coins": list(dict.fromkeys(o["coins"] + x["coins"]))[:8]}
        news[x["id"]] = x
    news = [x for x in news.values() if now - KEEP_NEWS_DAYS * DAY <= x["t"] <= now + 3600_000]
    news.sort(key=lambda x: -x["t"])
    events = {ekey(e): e for e in curated}
    macro_days = {e["d"] for e in curated if e["cat"] == "macro"}

    def add(e):
        if e["cat"] == "macro" and e["d"] in macro_days and re.search(r"FOMC|기준금리|소비자물가|비농업|실업률|생산자물가", e["title"]):
            return  # 직접 확인해 넣은 일정이 이미 있음
        if any(c["d"] == e["d"] and c["cat"] == e["cat"] and set(c["coins"]) & set(e["coins"]) for c in curated):
            return
        if e.get("est") and any(o["d"] == e["d"] and o["cat"] == e["cat"] and set(o["coins"]) & set(e["coins"]) for o in events.values()):
            return  # 같은 일을 다룬 다른 기사
        events.setdefault(ekey(e), e)
    for e in (prev.get("events") or []):
        if e.get("auto"):
            add(e)
    for e in macro:
        add(e)
    for x in fetched:
        if x["cat"] not in SCHEDULABLE or not x["coins"] or (PRICEY.search(x["title"]) and not x.get("x")):
            continue
        d = future_date(x["title"], x["t"])
        base = {"title": x["title"], "coins": x["coins"], "cat": x["cat"], "imp": x["imp"], "src": x["src"], "url": x["url"], "auto": 1}
        if d:
            add({"d": d, "tm": hhmm(x["title"]) if x["lang"] == "ko" else None, **base, "est": 1})
        elif x.get("x"):  # 날짜가 제목에 없는 거래소 공지는 공지가 올라온 날에 표시
            k = dt.datetime.fromtimestamp(x["t"] / 1000, KST)
            add({"d": k.date().isoformat(), "tm": ("예정" in x["title"] and hhmm(x["title"])) or k.strftime("%H:%M"), **base, "ann": 1})
    lo = dt.datetime.fromtimestamp(now / 1000 - KEEP_PAST_EVENT_DAYS * 86400, KST).date().isoformat()
    ev = sorted((e for e in events.values() if e["d"] >= lo), key=lambda e: (e["d"], e.get("tm") or "99", -e["imp"]))
    return {"updated": now, "sources": sources, "news": news[:MAX_NEWS], "events": ev}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", default="news/events.json")
    ap.add_argument("--prev")
    ap.add_argument("--out", default="latest.json")
    ap.add_argument("--offline", action="store_true", help="인터넷 수집 없이 직접 확인한 일정만")
    a = ap.parse_args()
    curated = json.load(open(a.events, encoding="utf-8"))["events"]
    prev = {}
    if a.prev and os.path.exists(a.prev) and os.path.getsize(a.prev):
        try:
            prev = json.load(open(a.prev, encoding="utf-8"))
        except ValueError:
            log("warning", "이전 파일을 읽지 못해 새로 시작합니다")
    fetched, macro, st = [], [], []
    if not a.offline:
        for sid, name, fn in SOURCES:
            try:
                r = fn()
                fetched += r
                st.append({"id": sid, "name": name, "ok": True, "n": len(r)})
            except Exception as e:
                st.append({"id": sid, "name": name, "ok": False, "n": 0, "err": f"{type(e).__name__} {str(e)[:200]}"})
        try:
            st.append({"id": "macro", "name": "경제지표 캘린더", "ok": True, "n": macro_week(macro)})
        except Exception as e:
            st.append({"id": "macro", "name": "경제지표 캘린더", "ok": False, "n": 0, "err": f"{type(e).__name__} {str(e)[:200]}"})
    out = build(curated, prev, fetched, macro, st, int(time.time() * 1000))
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    log("notice", "수집원: " + " | ".join(f"{s['name']} {s['n'] if s['ok'] else 'X ' + s['err']}" for s in st))
    log("notice", f"뉴스 {len(out['news'])}건, 일정 {len(out['events'])}건, {os.path.getsize(a.out) // 1024}KB")
    if os.environ.get("SAMPLE"):
        seen = {}
        for x in fetched:
            seen.setdefault(x["src"] if x.get("x") else x["lang"], []).append(f"{x['cat']}[{','.join(x['coins'])}] {x['title'][:80]}")
        for k, v in list(seen.items())[:7]:
            log("notice", f"표본 {k}: " + " ¦ ".join(v[:14]))
        log("notice", "자동 일정: " + " ¦ ".join(f"{e['d']} {e.get('tm') or ''} {e['cat']}[{','.join(e['coins'])}] {e['title'][:60]}" for e in out["events"] if e.get("auto"))[:6000])
    if not a.offline and not any(s["ok"] for s in st):
        log("error", "모든 수집원이 실패해 기존 데이터를 그대로 둡니다")
        sys.exit(1)


if __name__ == "__main__":
    main()
