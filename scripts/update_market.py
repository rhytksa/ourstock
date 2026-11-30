"""Update market snapshots without an LLM. Prices are provider daily closes."""
import json, math, os
from pathlib import Path
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo
from urllib.parse import quote
import yfinance as yf
import exchange_calendars as xcals
import pandas as pd
import requests
from io import StringIO

ROOT=Path(__file__).resolve().parents[1]
FILE=ROOT/"brief.json"
KST=ZoneInfo("Asia/Seoul")
now=datetime.now(timezone.utc)
today=now.astimezone(KST).date().isoformat()
specs=[
 ("kospi","코스피","^KS11","Asia/Seoul",time(15,40)),
 ("sp500","S&P 500","^GSPC","America/New_York",time(16,30)),
 ("usdkrw","원·달러","KRW=X","UTC",time(23,59)),
 ("vix","VIX","^VIX","America/New_York",time(16,30)),
]
def expected_close(key):
    cal=xcals.get_calendar("XKRX" if key=="kospi" else "XNYS")
    end=now.astimezone(KST if key=="kospi" else ZoneInfo("America/New_York")).date()
    sessions=cal.sessions_in_range(pd.Timestamp(end)-pd.Timedelta(days=14),pd.Timestamp(end))
    closed=[d for d in sessions if cal.session_close(d)+pd.Timedelta(minutes=10)<=pd.Timestamp(now)]
    if not closed:
        raise RuntimeError("Cannot establish last closed session")
    return closed[-1].date().isoformat()

def naver_kospi(expected):
    url="https://finance.naver.com/sise/sise_index_day.naver?code=KOSPI&page=1"
    response=requests.get(url,headers={"User-Agent":"Mozilla/5.0"},timeout=20)
    response.raise_for_status()
    rows=[]
    for table in pd.read_html(StringIO(response.text)):
        if "날짜" not in table.columns or "체결가" not in table.columns:
            continue
        for _,r in table.dropna(subset=["날짜","체결가"]).iterrows():
            date=pd.to_datetime(r["날짜"],errors="coerce")
            if pd.isna(date) or date.date().isoformat()>expected:
                continue
            value=float(str(r["체결가"]).replace(",",""))
            if math.isfinite(value) and value>0:
                rows.append({"date":date.date().isoformat(),"value":value})
    rows=sorted({r["date"]:r for r in rows}.values(),key=lambda r:r["date"])
    if len(rows)<2 or rows[-1]["date"]!=expected:
        raise RuntimeError("Naver KOSPI not current: "+expected)
    return {"key":"kospi",**rows[-1],"previous":rows[-2]["value"],"points":rows,
            "source":"네이버 증권 · 일별 시세","url":url}

def collect(key,name,ticker,zone,cutoff):
    local=now.astimezone(ZoneInfo(zone))
    expected=expected_close(key) if key!='usdkrw' else None
    try:
        hist=yf.Ticker(ticker).history(period="3mo",interval="1d",auto_adjust=False,raise_errors=True)
    except Exception:
        if key=='kospi':
            return naver_kospi(expected)
        raise
    rows=[]
    for stamp,value in hist["Close"].items():
        date=stamp.date()
        if (expected and date.isoformat()>expected) or (not expected and date>=local.date()):
            continue
        if math.isfinite(float(value)) and value>0:
            rows.append({"date":date.isoformat(),"value":round(float(value),4)})
    rows=sorted({r["date"]:r for r in rows}.values(),key=lambda r:r["date"])
    if len(rows)<2 or (expected and rows[-1]["date"]!=expected):
        if key=="kospi":
            return naver_kospi(expected)
        raise RuntimeError("Missing latest closed session: "+ticker+" "+str(expected))
    if (local.date()-datetime.fromisoformat(rows[-1]["date"]).date()).days>7:
        raise RuntimeError("Stale provider data: "+ticker)
    return {"key":key,**rows[-1],"previous":rows[-2]["value"],
            "points":rows[-45:],"source":"Yahoo Finance (일봉 종가)",
            "url":"https://finance.yahoo.com/quote/"+quote(ticker,safe="")+"/history/"}
def main():
    data=json.loads(FILE.read_text(encoding="utf-8"))
    metrics=[collect(*s) for s in specs]
    old=sorted(data["briefs"],key=lambda b:b["asOf"],reverse=True)
    for m in metrics:
        previous_dates=[p["date"] for b in old for p in b.get("metrics",[]) if p["key"]==m["key"]]
        if previous_dates and m["date"]<max(previous_dates):
            if m["key"]=="usdkrw":
                last=next(p for b in old for p in b["metrics"] if p["key"]=="usdkrw" and p["date"]==max(previous_dates))
                m.clear();m.update(last)
            else:
                raise RuntimeError("Refusing to replace newer observation: "+m["key"])
    parts=[f"{name} {m['value']:,.2f} ({m['date']}, {m['source']})" for m,(_,name,*_) in zip(metrics,specs)]
    brief={"asOf":today,"title":"한·미 주요 시장 지표 자동 집계",
           "summary":"; ".join(parts)+". 환율 기준은 출처에 따라 다릅니다. 뉴스와 인과관계는 별도 확인이 필요합니다.",
           "metrics":metrics,"news":[],
           "watch":[{"title":"한국은행 경제통계","detail":"금리·환율 공식 자료 확인","url":"https://ecos.bok.or.kr/"},
                    {"title":"금융위원회 보도자료","detail":"시장 관련 정책 원문 확인","url":"https://www.fsc.go.kr/no010101"},
                    {"title":"한국거래소 정보데이터시스템","detail":"국내 증시 거래일 및 수급 확인","url":"https://data.krx.co.kr/"}],
           "updatedAt":now.isoformat().replace("+00:00","Z")}
    # Preserve manually authored briefings instead of replacing their news.
    same=next((b for b in old if b["asOf"]==today),None)
    if same and same.get("news"):
        brief["title"]=same["title"]
        brief["summary"]=same["summary"]+" 최신 수집 지표: "+"; ".join(parts)+"."
        brief["news"]=same["news"]
        brief["watch"]=same["watch"]
    data["briefs"]=[brief]+[b for b in old if b["asOf"]!=today]
    data["available"]=True
    temp=FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(temp,FILE)
    print(today,parts)
if __name__=="__main__":
    main()
