"""Update market snapshots without an LLM. Prices are provider daily closes."""
import json, math, os
from pathlib import Path
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo
from urllib.parse import quote
import yfinance as yf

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
def collect(key,name,ticker,zone,cutoff):
    local=now.astimezone(ZoneInfo(zone))
    hist=yf.Ticker(ticker).history(period="3mo",interval="1d",auto_adjust=False,raise_errors=True)
    rows=[]
    for stamp,value in hist["Close"].items():
        date=stamp.date()
        if date>local.date() or (date==local.date() and (key=="usdkrw" or local.time()<cutoff)):
            continue
        if math.isfinite(float(value)) and value>0:
            rows.append({"date":date.isoformat(),"value":round(float(value),4)})
    rows=sorted({r["date"]:r for r in rows}.values(),key=lambda r:r["date"])
    if len(rows)<2:
        raise RuntimeError("Insufficient data: "+ticker)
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
            raise RuntimeError("Refusing to replace newer observation: "+m["key"])
    parts=[f"{name} {m['value']:,.2f} ({(m['value']/m['previous']-1)*100:+.2f}%, {m['date']})" for m,(_,name,*_) in zip(metrics,specs)]
    brief={"asOf":today,"title":"한·미 주요 시장 지표 자동 집계",
           "summary":"; ".join(parts)+". 환율은 Yahoo 일봉이며 서울 15:30 기준가가 아닙니다. 뉴스와 인과관계는 별도 확인이 필요합니다.",
           "metrics":metrics,"news":[],
           "watch":[{"title":"한국은행 경제통계","detail":"금리·환율 공식 자료 확인","url":"https://ecos.bok.or.kr/"},
                    {"title":"금융위원회 보도자료","detail":"시장 관련 정책 원문 확인","url":"https://www.fsc.go.kr/no010101"},
                    {"title":"한국거래소 정보데이터시스템","detail":"국내 증시 거래일 및 수급 확인","url":"https://data.krx.co.kr/"}],
           "updatedAt":now.isoformat().replace("+00:00","Z")}
    # Preserve manually authored briefings instead of replacing their news.
    same=next((b for b in old if b["asOf"]==today),None)
    if same and same.get("news"):
        raise RuntimeError("A curated briefing already exists for today; preserve it.")
    data["briefs"]=[brief]+[b for b in old if b["asOf"]!=today]
    data["available"]=True
    temp=FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(temp,FILE)
    print(today,parts)
if __name__=="__main__":
    main()
