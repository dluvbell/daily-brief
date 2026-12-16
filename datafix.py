# 데이터 공백 메우기 (2026-12-16 추가)
# 문제: Yahoo 일봉은 마지막 거래일 행이 있어도 종가가 비어(null) 있을 때가 있다. 그대로 dropna 하면 하루 전 데이터로 판정하게 된다.
# 원칙: 기대 거래일(가장 최근에 끝난 미국 정규장)의 값이 Yahoo 일봉에 없으면 다른 곳에서 채운다. 끝내 못 채우면 '누락'으로 기록해 브리프가 숨기지 않게 한다.
# 대체 순서: ① Nasdaq API 일봉(다른 공급처, 종가·고가·저가·거래량) ② Yahoo 5분봉을 정규장 시간으로 묶은 값(같은 Yahoo지만 다른 데이터)
# VIX·VIX3M은 Nasdaq에 없고 CBOE는 이 환경에서 막혀 있어 ②만 가능하다.
import json, urllib.request, datetime as dt
import numpy as np, pandas as pd

H = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
NQ = {"QQQ": ("QQQ", "etf"), "QLD": ("QLD", "etf"), "TQQQ": ("TQQQ", "etf"), "BMNR": ("BMNR", "stocks"),
      "HYG": ("HYG", "etf"), "IEF": ("IEF", "etf"), "^NDX": ("NDX", "index"), "^NDXE": ("NDXE", "index"), "^SOX": ("SOX", "index")}
SESSION = set(NQ) | {"^VIX", "^VIX3M", "^GSPC"}   # 미국 정규장 기준 종목 (외환·선물·암호화폐·금리 지수 제외)
CLOSE_MIN = {"^VIX": 16 * 60 + 15, "^VIX3M": 16 * 60 + 15}  # VIX류는 16:15 ET 마감
LOG = []      # (종목, 날짜, 출처)
MISSING = []  # (종목, 날짜)
_cache = {}

def _j(u, t=30):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=t).read())

def _num(x):
    try: return float(str(x).replace("$", "").replace(",", ""))
    except Exception: return np.nan

def nasdaq(sym):
    """Nasdaq API 최근 약 1달 일봉 (날짜 오름차순). 실패하면 None."""
    if sym not in NQ: return None
    if ("nq", sym) in _cache: return _cache[("nq", sym)]
    s, ac = NQ[sym]; t = dt.date.today(); f = t - dt.timedelta(days=40)
    try:
        rows = _j(f"https://api.nasdaq.com/api/quote/{s}/historical?assetclass={ac}&fromdate={f}&limit=40&todate={t}")["data"]["tradesTable"]["rows"]
        df = pd.DataFrame({k: [_num(r.get(k)) for r in rows] for k in ("open", "high", "low", "close", "volume")},
                          index=pd.to_datetime([r["date"] for r in rows])).sort_index()
        df = df[~df.index.duplicated(keep="last")].dropna(subset=["close"])
    except Exception:
        df = None
    _cache[("nq", sym)] = df; return df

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
    """가장 최근에 끝난 미국 정규장 날짜. Nasdaq QQQ 마지막 날짜와 Yahoo QQQ 메타(16:00 이후 체결)의 날짜 중 늦은 것."""
    if "exp" in _cache: return _cache["exp"]
    cands = []
    n = nasdaq("QQQ")
    if n is not None and len(n): cands.append(n.index[-1].normalize())
    try:
        m = _j("https://query1.finance.yahoo.com/v8/finance/chart/QQQ?range=5d&interval=1d")["chart"]["result"][0]["meta"]
        t = pd.to_datetime(m["regularMarketTime"], unit="s", utc=True).tz_convert("America/New_York").tz_localize(None)
        if t.hour * 60 + t.minute >= 16 * 60: cands.append(t.normalize())
        elif t.normalize() < pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize(): cands.append(t.normalize())
    except Exception:
        pass
    _cache["exp"] = max(cands) if cands else None
    return _cache["exp"]

def _gap_days(last, exp, n):
    """last 다음부터 exp까지 채워야 할 거래일 목록. Nasdaq 날짜를 거래일 달력으로 쓴다(없으면 exp 하나만)."""
    if n is not None and len(n):
        days = [d for d in n.index if last < d <= exp]
        if exp not in days and exp > last: days.append(exp)
        return sorted(set(days))
    return [exp] if exp > last else []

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
    n = nasdaq(sym); add = {}
    for d in _gap_days(last, exp, nasdaq("QQQ")):
        if n is not None and d in n.index:
            add[d] = n.loc[d].to_dict(); LOG.append((sym, str(d.date()), "Nasdaq 일봉"))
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
    return {"기대거래일": str(exp.date()) if exp is not None else "모름",
            "대체": [f"{a} {b} ← {c}" for a, b, c in fills], "누락": [f"{a} {b}" for a, b in miss]}
