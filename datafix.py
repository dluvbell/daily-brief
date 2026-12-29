# 데이터 공백 메우기 (2026-12-16 추가)
# 문제: Yahoo 일봉은 마지막 거래일 행이 있어도 종가가 비어(null) 있을 때가 있다. 그대로 dropna 하면 하루 전 데이터로 판정하게 된다.
# 원칙: 기대 거래일(가장 최근에 끝난 미국 정규장)의 값이 Yahoo 일봉에 없으면 다른 곳에서 채운다. 끝내 못 채우면 '누락'으로 기록해 브리프가 숨기지 않게 한다.
# 대체 순서: ① 구글 시세(기록 시트 '가격 확인' 탭의 GOOGLEFINANCE 값을 google_prices.json으로 저장한 것) ② Yahoo 5분봉을 정규장 시간으로 묶은 값
# 2026-12-29: Nasdaq API가 응답하지 않아(12/17 기준일부터) 구글 시세로 교체. 구글은 VIX·VIX3M·S&P500도 준다.
#             마지막 날뿐 아니라 중간에 빈 거래일도 채운다(12/18이 조용히 빠져 채점이 하루 밀린 문제).
import json, os, urllib.request
import numpy as np, pandas as pd

H = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
SESSION = {"QQQ", "QLD", "TQQQ", "BMNR", "HYG", "IEF", "^NDX", "^NDXE", "^SOX", "^GSPC", "^VIX", "^VIX3M"}   # 미국 정규장 기준 종목 (외환·선물·암호화폐·금리 지수 제외)
GFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "google_prices.json")  # get_values('가격 확인'!A3:C14) 결과
CLOSE_MIN = {"^VIX": 16 * 60 + 15, "^VIX3M": 16 * 60 + 15}  # VIX류는 16:15 ET 마감
LOG = []      # (종목, 날짜, 출처)
MISSING = []  # (종목, 날짜)
_cache = {}

def _j(u, t=30):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=t).read())

def _num(x):
    try: return float(str(x).replace(",", ""))
    except Exception: return np.nan

def google(sym):
    """구글 시세 최근 20일 일봉 (날짜 오름차순). 파일이 없거나 그 종목이 비어 있으면 None."""
    if "g" not in _cache:
        out = {}
        try:
            t = open(GFILE, encoding="utf-8").read()
            for row in json.JSONDecoder().raw_decode(t[t.index("{"):])[0]["values"]:
                if len(row) < 3 or row[0] not in SESSION: continue
                p = [x.split("|") for x in row[2].split(";")]
                p = [x for x in p if len(x) == 6 and x[0][:2] == "20"]
                df = pd.DataFrame([[_num(v) for v in x[1:]] for x in p], columns=["open", "high", "low", "close", "volume"],
                                  index=pd.to_datetime([x[0] for x in p])).sort_index()
                df = df[~df.index.duplicated(keep="last")].dropna(subset=["close"])
                if len(df): out[row[0]] = df
        except Exception:
            pass
        _cache["g"] = out
    return _cache["g"].get(sym)

def intraday(sym, d):
    """Yahoo 5분봉을 d일 정규장(09:30~마감)으로 묶은 OHLCV. 없으면 None."""
    key = ("yi", sym)
    if key not in _cache:
        try:
            r = _j(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=5d&interval=5m")["chart"]["result"][0]
            q = r["indicators"]["quote"][0]
            i = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert("America/New_York").tz_localize(None)
            _cache[key] = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")}, index=i).dropna(subset=["close"])
        except Exception:
            _cache[key] = None
    x = _cache[key]
    if x is None: return None
    end = CLOSE_MIN.get(sym, 16 * 60)
    m = (x.index.normalize() == d) & (x.index.hour * 60 + x.index.minute >= 9 * 60 + 30) & (x.index.hour * 60 + x.index.minute < end)
    b = x[m]
    if len(b) < 60: return None  # 정규장 대부분(78개 중 60개 이상)이 있어야 인정
    return {"open": b.open.iloc[0], "high": b.high.max(), "low": b.low.min(), "close": b.close.iloc[-1], "volume": b.volume.sum()}

def expected_session():
    """가장 최근에 끝난 미국 정규장 날짜. 구글 QQQ 마지막 날짜와 Yahoo QQQ 메타(16:00 이후 체결)의 날짜 중 늦은 것."""
    if "exp" in _cache: return _cache["exp"]
    cands = []
    now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
    n = google("QQQ")
    if n is not None:  # 장중·마감 직후에는 오늘 행이 아직 확정이 아니므로 제외
        d = [x for x in n.index if x < now.normalize() or now.hour * 60 + now.minute >= 16 * 60 + 15]
        if d: cands.append(d[-1])
    try:
        m = _j("https://query1.finance.yahoo.com/v8/finance/chart/QQQ?range=5d&interval=1d")["chart"]["result"][0]["meta"]
        t = pd.to_datetime(m["regularMarketTime"], unit="s", utc=True).tz_convert("America/New_York").tz_localize(None)
        if t.hour * 60 + t.minute >= 16 * 60: cands.append(t.normalize())
        elif t.normalize() < pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize(): cands.append(t.normalize())
    except Exception:
        pass
    _cache["exp"] = max(cands) if cands else None
    return _cache["exp"]

def _yahoo_days():
    """최근 5거래일(Yahoo QQQ 5분봉의 날짜). 구글 시세가 없을 때 거래일 달력으로 쓴다."""
    intraday("QQQ", pd.Timestamp("1900-01-01")); x = _cache.get(("yi", "QQQ"))
    return sorted(set(x.index.normalize())) if x is not None else []

def _gap_days(df, last, exp):
    """exp까지 비어 있는 거래일(중간에 빈 날 포함). 거래일 달력 = 구글 QQQ 날짜, 없으면 Yahoo 5분봉 날짜."""
    n = google("QQQ"); cal = list(n.index) if n is not None else _yahoo_days()
    first = df.index[0] if len(df) else last
    days = {d for d in cal if first < d <= exp and d not in df.index}
    if exp > last: days.add(exp)
    return sorted(days)

def fix_df(df, sym):
    try:
        return _fix_df(df, sym)
    except Exception as e:  # 보정이 실패해도 원래 데이터는 살리고, 실패를 기록
        MISSING.append((sym, f"보정 실패 {type(e).__name__}"))
        return df

def _fix_df(df, sym):
    """OHLCV 일봉(DataFrame, 날짜 인덱스, close 열) — 기대 거래일 뒤 행 제거, 빈 날 채움."""
    if sym not in SESSION or df is None: return df
    exp = expected_session()
    if exp is None: return df
    df = df.dropna(subset=["close"]); df = df[df.index <= exp]
    last = df.index[-1] if len(df) else pd.Timestamp("1900-01-01")
    n = google(sym); add = {}
    for d in _gap_days(df, last, exp):
        if n is not None and d in n.index:
            add[d] = n.loc[d].to_dict(); LOG.append((sym, str(d.date()), "구글 시세"))
        else:
            b = intraday(sym, d)
            if b: add[d] = b; LOG.append((sym, str(d.date()), "Yahoo 5분봉 묶음"))
            else: MISSING.append((sym, str(d.date())))
    if add:
        df = pd.concat([df, pd.DataFrame.from_dict(add, orient="index")[df.columns.intersection(["open", "high", "low", "close", "volume"])]]).sort_index()
    return df

def fix_series(s, sym):
    """종가 시계열(regime.yfull 등)에 같은 처리."""
    if sym not in SESSION or s is None: return s
    f = fix_df(pd.DataFrame({"close": s}), sym)
    return f.close

def report():
    """브리프에 넣을 한 줄. 누락이 있으면 그 종목의 판정을 보류해야 한다."""
    exp = expected_session()
    fills = sorted(set(LOG)); miss = sorted(set(MISSING))
    g = google("QQQ")
    return {"기대거래일": str(exp.date()) if exp is not None else "모름",
            "구글시세": f"{len(_cache['g'])}종목, 마지막 {g.index[-1].date()}" if g is not None else "못 읽음",
            "대체": [f"{a} {b} ← {c}" for a, b, c in fills], "누락": [f"{a} {b}" for a, b in miss]}
