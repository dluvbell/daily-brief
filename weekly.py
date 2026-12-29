# 주간 요약과 비상 점검 (2026-12-29 추가). 국면 규칙·문턱은 regime.py 그대로 씀.
#   python3 -I weekly.py          지난 7일(예: 화~월) 거래일별 표와 주간 등락
#   python3 -I weekly.py --alert  오늘 종가 기준 비상 조건만 확인: T1 강제청산 / VIX 30 상향 돌파
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
import datafix as DF, regime as RG

def table():
    d, miss = RG.load(); f = RG.features(d); t, s = RG.label(f)
    f = f.loc[t.index].copy(); f["T"] = t; f["S"] = s
    return f, miss

def alerts(F):
    """행마다 비상 사유 목록. T1인 날, VIX가 전일 30 미만에서 30 이상이 된 날."""
    pv = F.vix.shift(1)
    return [(["T1 강제청산"] if a == "T1 강제청산" else []) + ([f"VIX 30 상향 돌파({v:.1f})"] if v >= 30 > p else []) for a, v, p in zip(F["T"], F.vix, pv)]

def alert():
    today = pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize(); exp = DF.expected_session()
    if exp is None: print("ALERT: 점검실패 (거래일 확인 못 함)"); return
    if exp != today: print(f"ALERT: 없음 (오늘 정규장 종가 없음 - 휴장이거나 아직 마감 전, 마지막 거래일 {exp.date()})"); return
    F, miss = table(); rep = DF.report()
    if miss or rep["누락"] or F.index[-1] != today:
        print(f"ALERT: 점검실패 (못 받은 자료: {miss or ''} {rep['누락'] or ''}, 마지막 판정일 {F.index[-1].date()})"); return
    r, a = F.iloc[-1], alerts(F.iloc[-2:])[-1]
    print("ALERT: " + (" + ".join(a) if a else "없음"))
    print(f"기준 {today.date()} 종가 | QQQ {r.c:.2f} ({r.r1*100:+.2f}%, 10일 {r.r10*100:+.1f}%) | VIX {r.vix:.2f} (VIX/VIX3M {r.vr:.2f}) | 신용 10일 {r.cr10*100:+.1f}% | USDJPY 5일 {r.jpy5*100:+.1f}% | {r['T']} / {r['S']}")

def week():
    F, miss = table(); last = F.index[-1]
    W = F[F.index > last - pd.Timedelta(days=7)]; ref = F[F.index < W.index[0]].index[-1]
    al = alerts(F)[-len(W):]
    print(f"[주간 표] {W.index[0].date()} ~ {last.date()} ({len(W)}거래일), 비교 기준 = {ref.date()} 종가")
    if miss: print(" 못 받은 자료:", miss)
    for (i, r), a in zip(W.iterrows(), al):
        k = F.index.get_loc(i); fl = RG.mode_flags(F.iloc[:k + 1])
        print(f" {i:%m-%d}({'월화수목금토일'[i.dayofweek]}) QQQ {r.c:.2f} {r.r1*100:+.2f}% ({r.z:+.1f}σ) | VIX {r.vix:.2f}, VIX/VIX3M {r.vr:.2f} | {r['T']} / {r['S']}" + (f" | 경보: {'; '.join(dict.fromkeys(a + fl))}" if a or fl else ""))
    a, b = F.loc[ref], F.loc[last]
    print(f" 국면: {a['T']} / {a['S']} → {b['T']} / {b['S']} | VIX {a.vix:.2f} → {b.vix:.2f}")
    out = []
    for nm, sym, utc in (("QQQ", "QQQ", False), ("BMNR", "BMNR", False), ("ETH(UTC 일봉)", "ETH-USD", True), ("BTC(UTC 일봉)", "BTC-USD", True), ("SOX", "^SOX", False), ("S&P500", "^GSPC", False), ("HYG", "HYG", False), ("IEF", "IEF", False)):
        s = RG.yfull(sym, adj=False, utc_date=utc)
        if s is None: out.append(f"{nm} 못 받음"); continue
        x, y = s[s.index <= ref].iloc[-1], s[s.index <= last].iloc[-1]
        out.append(f"{nm} {x:,.2f} → {y:,.2f} ({(y/x-1)*100:+.1f}%)")
    print(" 주간 등락: " + " | ".join(out))
    now = pd.Timestamp.now(tz="UTC").tz_localize(None).normalize()  # 주말 포함: 암호화폐는 매일 거래 (UTC 일봉, 끝난 날만)
    for nm, sym in (("ETH", "ETH-USD"), ("BTC", "BTC-USD")):
        c = RG.yfull(sym, adj=False, utc_date=True)
        if c is None: print(f" {nm} 요일별: 못 받음"); continue
        c = c[c.index < now]; ch = (c.pct_change() * 100).iloc[-7:]
        print(f" {nm} 요일별(주말 포함, UTC): " + " | ".join(f"{i:%m-%d}({'월화수목금토일'[i.dayofweek]}) {v:+.1f}%" for i, v in ch.items()))
    print(" [데이터 점검]", DF.report())

if __name__ == "__main__":
    try: alert() if "--alert" in sys.argv else week()
    except Exception as e: print(("ALERT: 점검실패 " if "--alert" in sys.argv else "주간 표 실패 ") + f"({type(e).__name__}: {e})")
