"""Collect dated RSS headlines and official filings; no LLM or paid API."""
import re
import html
import calendar
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlencode, urlsplit
import feedparser
import requests

KST=ZoneInfo("Asia/Seoul")
LOG=logging.getLogger(__name__)
HEADERS={"User-Agent":"OurStock/1.0 (+https://github.com/rhytksa/ourstock)"}
def google(query):
    return "https://news.google.com/rss/search?"+urlencode({"q":query+" when:3d","hl":"ko","gl":"KR","ceid":"KR:ko"})

# Independent sources: one unavailable feed must not block others.
FEEDS=[
 ("한국","국내 증시",google("(코스피 OR 코스닥) (마감 OR 외국인 OR 반도체 OR 환율)"),"news"),
 ("미국","미국 증시",google("(뉴욕증시 OR S&P500 OR 나스닥) (마감 OR 연준 OR 엔비디아)"),"news"),
 ("정책","한국은행","https://www.bok.or.kr/portal/bbs/B0000552/news.rss?menuNo=200690","official"),
 ("정책","금융위원회","https://www.fsc.go.kr/about/fsc_bbs_rss/?fid=0111","official"),
 ("정책","미국 연방준비제도","https://www.federalreserve.gov/feeds/press_monetary.xml","official"),
 ("공시","금감원 DART","https://dart.fss.or.kr/api/todayRSS.xml","dart"),
 ("공시","미국 SEC","https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&owner=exclude&count=40&output=atom","sec"),
]
RULES=[
 (r"기준금리|금리|FOMC|interest rate|monetary policy|federal funds|연준", "금리·유동성 변화는 할인율과 주식 밸류에이션에 영향을 줄 수 있습니다. 실제 정책과 시장 반응을 확인할 필요가 있습니다."),
 (r"환율|달러|외환|exchange rate", "환율 변동은 외국인 수급과 수출기업 실적에 영향을 줄 수 있습니다. 실제 환율과 업종별 움직임을 비교할 필요가 있습니다."),
 (r"물가|인플레이션|CPI|PCE|inflation|고용|jobs|employment", "물가·고용 지표는 통화정책 기대와 채권금리의 변수입니다. 발표치와 시장 예상치를 비교할 필요가 있습니다."),
 (r"반도체|엔비디아|삼성전자|하이닉스|AI|semiconductor|NVIDIA", "반도체·AI 관련 소식은 해당 업종과 지수 비중이 큰 종목의 투자심리에 영향을 줄 수 있습니다."),
 (r"자기주식|자사주|배당|buyback|dividend", "주주환원 관련 공시는 주당 가치와 수급에 영향을 줄 수 있습니다. 규모·조건을 원문에서 확인하세요."),
 (r"실적|영업이익|매출|손익|earnings|results|10-Q|10-K", "실적 관련 정보는 이익 전망과 기업 가치에 영향을 줄 수 있습니다. 시장 예상치와 비교하세요."),
 (r"유상증자|전환사채|신주|capital raising", "자금조달 공시는 재무구조와 주당 가치에 영향을 줄 수 있습니다. 발행조건과 희석 가능성을 확인하세요."),
 (r"공급계약|수주|합병|인수|merger|acquisition", "계약·거래 규모와 이행 조건은 향후 실적에 영향을 줄 수 있습니다. 구체적 조건을 확인하세요."),
 (r"관세|무역|tariff|trade", "무역정책은 수출입 비용과 기업 실적 전망에 영향을 줄 수 있습니다. 시행 시점과 적용 범위를 확인하세요."),
 (r"외국인|기관|순매수|순매도|수급", "투자자별 수급은 단기 주가 변동의 참고 지표입니다. 거래대금과 업종별 흐름을 함께 확인하세요."),
]
DART_MAJOR=re.compile(r"삼성전자|SK하이닉스|현대차|기아|LG에너지솔루션|셀트리온|NAVER|카카오|한화에어로스페이스|삼성바이오로직스|KB금융|신한지주|POSCO홀딩스",re.I)
DART_IMPORTANT=re.compile(r"실적|손익|매출|영업이익|자기주식|배당|유상증자|전환사채|공급계약|합병|분할|인수|투자|주요사항보고서|사업보고서|분기보고서|반기보고서",re.I)
SEC_MAJOR=re.compile(r"NVIDIA|APPLE INC|MICROSOFT|ALPHABET|AMAZON|META PLATFORMS|TESLA|BROADCOM|ADVANCED MICRO DEVICES|JPMORGAN",re.I)
POLICY_RE=re.compile(r"금리|금융시장|외환|환율|물가|경제|성장|증시|자본시장|공매도|금융안정|대출|가계부채|monetary|FOMC|rate|inflation",re.I)
def clean(v):
    return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]*>"," ",str(v or "")))).strip()
def item_time(entry):
    for key in ("published_parsed","updated_parsed","created_parsed"):
        val=entry.get(key)
        if val:
            return datetime.fromtimestamp(calendar.timegm(val),timezone.utc)
    # Some Korean RSS feeds publish a date without a time.
    for key in ("published","updated","date"):
        val=str(entry.get(key,""))
        match=re.match(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})",val)
        if match:
            try:return datetime(*map(int,match.groups()),tzinfo=KST)
            except ValueError:pass
    return None
def impact(title,kind):
    for pattern,comment in RULES:
        if re.search(pattern,title,re.I):
            return "자동 분류: "+comment
    if kind in ("dart","sec"):
        return "자동 분류: 기업 공시입니다. 공시 원문을 확인해야 시장 영향의 방향과 규모를 판단할 수 있습니다."
    return "자동 수집: 관련 시장 동향을 확인하세요. 기사 제목만으로 주가 변동의 원인을 단정할 수 없습니다."
def valid_link(value):
    try:
        u=urlsplit(value)
        if u.scheme=="http":
            value="https://"+value[7:]
            u=urlsplit(value)
        return value if u.scheme=="https" and u.hostname and not u.username and not u.password else ""
    except ValueError:return ""
def parse_entries(entries,region,source,kind,now):
    out=[]
    for e in entries:
        title=clean(e.get("title"))
        stamp=item_time(e)
        link=valid_link(e.get("link",""))
        if not title or not stamp or not link or stamp>now+timedelta(minutes=5) or stamp<now-timedelta(days=3):
            continue
        day=stamp.astimezone(KST).date().isoformat()
        if day>now.astimezone(KST).date().isoformat():continue
        if kind=="dart" and not (DART_MAJOR.search(title) or DART_IMPORTANT.search(title)):continue
        if kind=="sec" and not SEC_MAJOR.search(title):continue
        if kind=="official" and not POLICY_RE.search(title):continue
        publisher=clean((e.get("source") or {}).get("title")) if kind=="news" else source
        if kind=="news" and publisher and title.endswith(" - "+publisher):
            title=title[:-len(" - "+publisher)]
        out.append({"region":region,"date":day,"source":(publisher or source)[:55],"title":title[:110],
                    "impact":impact(title,kind)[:200],"url":link})
    return sorted(out,key=lambda x:x["date"],reverse=True)
def collect_news(now=None):
    now=now or datetime.now(timezone.utc)
    groups={k:[] for k in ("한국","미국","정책","공시")}
    failed=[];ok=[]
    for region,source,url,kind in FEEDS:
        try:
            response=requests.get(url,headers=HEADERS,timeout=15)
            response.raise_for_status()
            parsed=feedparser.parse(response.content)
            if not parsed.version:raise ValueError("Not an RSS/Atom feed")
            items=parse_entries(parsed.entries,region,source,kind,now)
            # Limit each feed, so one publisher does not crowd out the others.
            groups[region].extend(items[:4 if kind=="news" else 2])
            ok.append(source)
            LOG.info("%s: %s entries accepted",source,len(items))
        except Exception as exc:
            LOG.warning("%s feed unavailable: %s",source,type(exc).__name__)
            failed.append(source)
    seen=set();out=[]
    for region,items in groups.items():
        count=0
        for item in sorted(items,key=lambda x:x["date"],reverse=True):
            key=re.sub(r"[^\w]","",item["title"]).casefold()
            if not key or key in seen:continue
            seen.add(key);out.append(item);count+=1
            if count==4:break
    return out,ok,failed
