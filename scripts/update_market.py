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
from update_news import collect_news
import logging
logging.basicConfig(level=logging.INFO)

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
    old=sorted(data["briefs"],key=lambda b:b["asOf"],reverse=True)
    metrics=[]; stale=[]
    for spec in specs:
        try:
            metrics.append(collect(*spec))
        except Exception as exc:
            logging.warning("Market source unavailable %s: %s",spec[0],type(exc).__name__)
            candidates=[p for b in old for p in b.get("metrics",[]) if p["key"]==spec[0]]
            if candidates:
                metrics.append(max(candidates,key=lambda p:p["date"]).copy())
                stale.append(spec[1])
    if not metrics:
        raise RuntimeError("No market data available")
    for m in metrics:
        previous_dates=[p["date"] for b in old for p in b.get("metrics",[]) if p["key"]==m["key"]]
        if previous_dates and m["date"]<max(previous_dates):
            if m["key"]=="usdkrw":
                last=next(p for b in old for p in b["metrics"] if p["key"]=="usdkrw" and p["date"]==max(previous_dates))
                m.clear();m.update(last)
            else:
                last=next(p for b in old for p in b["metrics"] if p["key"]==m["key"] and p["date"]==max(previous_dates))
                m.clear();m.update(last)
                stale.append(next(spec[1] for spec in specs if spec[0]==m["key"]))
    names={spec[0]:spec[1] for spec in specs}
    parts=[f"{names[m['key']]} {m['value']:,.2f} ({m['date']})" for m in metrics]
    news,ok,failed=collect_news(now)
    status=("지표 갱신 지연: "+", ".join(dict.fromkeys(stale))+". 기존 관측값 유지. ") if stale else ""
    status+="뉴스·공시 "+str(len(news))+"건 수집. "
    if failed:status+="일부 출처 접속 실패: "+", ".join(failed)+". "
    summary=(status+"; ".join(parts)+". 환율 기준은 출처별로 다릅니다. 시장 영향은 제목 기반 참고 설명입니다.")[:440]
    brief={"asOf":today,"title":"한·미 주요 시장 지표 자동 집계",
           "summary":summary,
           "metrics":metrics,"news":news,
           "watch":[{"title":"한국은행 경제통계","detail":"금리·환율 공식 자료 확인","url":"https://ecos.bok.or.kr/"},
                    {"title":"금융위원회 보도자료","detail":"시장 관련 정책 원문 확인","url":"https://www.fsc.go.kr/no010101"},
                    {"title":"한국거래소 정보데이터시스템","detail":"국내 증시 거래일 및 수급 확인","url":"https://data.krx.co.kr/"}],
           "updatedAt":now.isoformat().replace("+00:00","Z")}
    # Preserve manually authored briefings instead of replacing their news.
    same=next((b for b in old if b["asOf"]==today),None)
    if same and same.get("news"):
        manual=[x for x in same["news"] if not x.get("impact","").startswith(("자동 분류:","자동 수집:"))]
        retained=manual+[x for x in same["news"] if x not in manual and not any(n["region"]==x["region"] for n in news)]
        seen=set();merged=[]
        for item in retained+news:
            if item["url"] in seen:continue
            seen.add(item["url"]);merged.append(item)
        brief["news"]=merged[:24]
        if manual and not same["title"].startswith("한·미 주요 시장 지표 자동 집계"):
            brief["title"]=same["title"]
            brief["watch"]=same["watch"]
    data["briefs"]=[brief]+[b for b in old if b["asOf"]!=today]
    data["available"]=True
    temp=FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(temp,FILE)
    print(today,parts)
if __name__=="__main__":
    main()
