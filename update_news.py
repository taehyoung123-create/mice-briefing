"""Build only index.html into _site. RSS URL is supplied through Actions Secrets."""
import os, re, json, sys, html
from pathlib import Path
from html.parser import HTMLParser
from urllib.request import Request, urlopen
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timezone
import xml.etree.ElementTree as ET
class Text(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]
    def handle_data(self, data): self.parts.append(data)
def plain(s):
    p=Text(); p.feed(s or ''); return ' '.join(''.join(p.parts).split())
def parse_feed(data):
    root=ET.fromstring(data)
    if root.tag!='{http://www.w3.org/2005/Atom}feed': raise ValueError('Expected Google Alerts Atom feed')
    ns={'a':'http://www.w3.org/2005/Atom'}; items=[]; seen=set()
    for e in root.findall('a:entry',ns):
        title=plain(e.findtext('a:title','',ns)); link=e.find('a:link',ns)
        url=link.get('href','') if link is not None else ''
        parsed=urlparse(url)
        if parsed.hostname in ('google.com','www.google.com') and parsed.path=='/url':
            url=parse_qs(parsed.query).get('url',[''])[0]
        parsed=urlparse(url)
        if parsed.scheme not in ('http','https') or not parsed.hostname or not title: continue
        if url in seen: continue
        seen.add(url)
        raw=e.findtext('a:published','',ns)
        try: stamp=datetime.fromisoformat(raw.replace('Z','+00:00')).astimezone(timezone.utc).isoformat()
        except ValueError: stamp=''
        items.append(dict(title=title,url=url,source=parsed.hostname.removeprefix('www.'),date=stamp,category='MICE'))
    return sorted(items,key=lambda x:x['date'],reverse=True)[:100]

from urllib.parse import urlencode, unquote
from urllib.error import HTTPError, URLError
from datetime import timedelta
import time
KST=timezone(timedelta(hours=9))
API='https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02'
KEYWORDS=['연수','교육','워크숍','워크샵','행사','국제회의','컨벤션','MICE','마이스','박람회','전시회','해외탐방','국외탐방','현장체험','수학여행','캠프','해커톤','리빙랩','성과공유','포럼','세미나','런케이션','인센티브','국외출장','해외출장']
class FetchError(Exception): pass
def safe_url(value):
    value=str(value or '').strip(); p=urlparse(value)
    return value if p.scheme in ('https','http') and p.hostname else ''
def read_url(url):
    for attempt in range(3):
        try:
            with urlopen(Request(url,headers={'User-Agent':'EduMiceBriefing/2.0'}),timeout=25) as r:
                raw=r.read(8_000_001)
            if len(raw)>8_000_000: raise FetchError('RESPONSE_TOO_LARGE')
            return raw
        except HTTPError as e:
            if e.code not in (429,500,502,503,504) or attempt==2: raise FetchError('HTTP_'+str(e.code)) from None
        except (URLError,TimeoutError):
            if attempt==2: raise FetchError('NETWORK_TIMEOUT') from None
        time.sleep(2*(attempt+1))
def decode_api(raw):
    try:
        r=json.loads(raw).get('response',{})
        code=str(r.get('header',{}).get('resultCode','MISSING'))
        if code not in ('00','0','0000'): raise FetchError('API_'+re.sub('[^A-Za-z0-9_]','',code)[:30])
        body=r.get('body')
        if not isinstance(body,dict) or 'totalCount' not in body: raise FetchError('API_BODY_INVALID')
        items=body.get('items') or []
        if isinstance(items,dict): items=items.get('item',[])
        if isinstance(items,dict): items=[items]
        if not isinstance(items,list): raise FetchError('API_ITEMS_INVALID')
        return items,int(body['totalCount'])
    except (json.JSONDecodeError,UnicodeDecodeError):
        try:
            root=ET.fromstring(raw)
            codes=[e.text for e in root.iter() if e.tag.split('}')[-1] in ('returnReasonCode','resultCode')]
            code=codes[0] if codes else 'XML_ERROR'
        except ET.ParseError: code='INVALID_RESPONSE'
        raise FetchError('API_'+re.sub('[^A-Za-z0-9_]','',str(code))[:30]) from None
def korean_date(value):
    value=str(value or '').strip()
    if not value:return ''
    try:
        d=datetime.fromisoformat(value)
        return (d.replace(tzinfo=KST) if d.tzinfo is None else d).isoformat()
    except ValueError:return ''
def money(value):
    s=str(value or '').replace(',','').strip()
    try:return float(s) if s else None
    except ValueError:return None
def normalize_bid(x):
    files=[]
    for n in range(1,11):
        u=safe_url(x.get('ntceSpecDocUrl'+str(n)))
        if u: files.append({'name':str(x.get('ntceSpecFileNm'+str(n)) or '첨부문서 '+str(n)),'url':u})
    return dict(id=str(x.get('bidNtceNo','')),revision=str(x.get('bidNtceOrd','')),title=str(x.get('bidNtceNm','')),
      agency=str(x.get('ntceInsttNm','')),demand=str(x.get('dminsttNm','')),date=korean_date(x.get('bidNtceDt')),
      deadline=korean_date(x.get('bidClseDt')),budget=money(x.get('asignBdgtAmt')),estimated=money(x.get('presmptPrce')),
      kind=str(x.get('ntceKindNm','')),method=str(x.get('cntrctCnclsMthdNm','')),
      url=safe_url(x.get('bidNtceDtlUrl')) or safe_url(x.get('bidNtceUrl')),files=files,
      keywords=[k for k in KEYWORDS if k.casefold() in str(x.get('bidNtceNm','')).casefold()])
def collect_bids(key,now,request=read_url):
    if not key:raise FetchError('MISSING_DATA_GO_KR_SERVICE_KEY')
    key=unquote(key.strip()) # Accept either encoded or decoded portal key; never use unquote_plus.
    start=(now.astimezone(KST)-timedelta(days=6)).replace(hour=0,minute=0,second=0,microsecond=0)
    end=now.astimezone(KST); rows={}; calls=0
    for word in KEYWORDS:
        page=1
        while True:
            params={'serviceKey':key,'type':'json','numOfRows':100,'pageNo':page,'inqryDiv':1,
                'inqryBgnDt':start.strftime('%Y%m%d%H%M'),'inqryEndDt':end.strftime('%Y%m%d%H%M'),'bidNtceNm':word}
            data,total=decode_api(request(API+'?'+urlencode(params)));calls+=1
            for x in data:
                if not isinstance(x,dict) or not x.get('bidNtceNo'):continue
                ident=(str(x['bidNtceNo']),str(x.get('bidNtceOrd','')))
                rows[ident]=x
            if page*100>=total:break
            if not data or page>=10:raise FetchError('INCOMPLETE_PAGINATION')
            page+=1;time.sleep(.15)
    # Latest revision per notice among retrieved results. Original remains authoritative.
    latest={}
    def rev(x):
        try:return int(x.get('bidNtceOrd') or 0)
        except ValueError:return 0
    for x in rows.values():
        no=str(x['bidNtceNo'])
        if no not in latest or (rev(x),str(x.get('chgDt') or x.get('bidNtceDt') or ''))>(rev(latest[no]),str(latest[no].get('chgDt') or latest[no].get('bidNtceDt') or '')):latest[no]=x
    items=[normalize_bid(x) for x in latest.values()]
    items.sort(key=lambda x:x['date'],reverse=True)
    print('Bids fetched: '+str(len(items))+' notices / '+str(calls)+' requests')
    return {'updated':now.isoformat(),'status':'ok','message':'','start':start.isoformat(),'end':end.isoformat(),'keywords':KEYWORDS,'items':items}
def embedded(template,ident):
    m=re.search(r'<script id="'+ident+r'" type="application/json">(.*?)</script>',template,re.S)
    return json.loads(m[1]) if m else {'items':[],'updated':''}
def inject(template,ident,data):
    payload=json.dumps(data,ensure_ascii=False).replace('<','\\u003c')
    out,n=re.subn(r'(<script id="'+ident+r'" type="application/json">).*?(</script>)',lambda m:m[1]+payload+m[2],template,flags=re.S)
    if n!=1:raise FetchError('UPLOAD_NEW_INDEX_HTML')
    return out
def main():
    template=Path('index.html').read_text(encoding='utf-8'); previous=template
    # Retrieve last public deployment for per-source fallback, without exposing credentials.
    try:
        previous=read_url('https://taehyoung123-create.github.io/mice-briefing/').decode('utf-8')
    except Exception:pass
    now=datetime.now(timezone.utc); failures=[]; results={}
    for ident in ['news-data','bid-data']:
        try:
            if ident=='news-data':
                u=os.environ.get('MICE_RSS_URL','').strip();p=urlparse(u)
                if p.scheme!='https' or p.hostname!='www.google.com' or not p.path.startswith('/alerts/feeds/'):raise FetchError('INVALID_RSS_SECRET')
                result={'items':parse_feed(read_url(u)),'updated':now.isoformat(),'status':'ok','message':''}
                print('RSS fetched: '+str(len(result['items']))+' entries')
            else:result=collect_bids(os.environ.get('DATA_GO_KR_SERVICE_KEY',''),now)
        except Exception as e:
            code=str(e) if isinstance(e,FetchError) else type(e).__name__
            print('::warning::'+ident+' collection failed: '+code)
            failures.append(ident)
            try:result=embedded(previous,ident)
            except Exception:result=embedded(template,ident)
            result.update(status='error',message='수집 실패 ('+code+'). 이전 자료가 있으면 유지합니다. 운영자는 Actions 로그를 확인하세요.')
        results[ident]=result
    if len(failures)==2:raise FetchError('BOTH_SOURCES_FAILED_EXISTING_SITE_UNCHANGED')
    for ident,result in results.items():template=inject(template,ident,result)
    Path('_site').mkdir(exist_ok=True);Path('_site/index.html').write_text(template,encoding='utf-8')
    if failures:print('Partial update: '+','.join(failures)+' failed; failure is displayed on website.')
if __name__=='__main__':
    try:main()
    except Exception as e:
        print('Build failed: '+(str(e) if isinstance(e,FetchError) else type(e).__name__),file=sys.stderr);sys.exit(1)
