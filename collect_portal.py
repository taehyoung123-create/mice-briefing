"""Collect public procurement boards and merge into the existing static briefing."""
import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlencode
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup
from update_news import embedded, inject

KST = timezone(timedelta(hours=9))
BASE = "https://taehyoung123-create.github.io/mice-briefing/"
UA = "EduMiceBriefing/3.0 (+public procurement monitoring)"
INCLUDE = re.compile(r"연수|교육|워크[숍샵]|행사|국제회의|컨벤션|MICE|마이스|박람회|포럼|세미나|해커톤|런케이션|리빙랩|캠프|교류|해외|글로벌|역량강화|콘텐츠|마케팅|홍보", re.I)
EXCLUDE = re.compile(r"서버\s*구매|장비\s*구매|시설\s*공사|환경\s*개선공사|시스템\s*유지보수|소프트웨어\s*구매|사용권|라이선스|기자재\s*구매|장비\s*구입|(?:보조인력|직원|근로자)\s*모집")
CANCEL = re.compile(r"취소|유찰|재공고|재입찰|정정|변경|연장")
session = requests.Session()
session.headers['User-Agent'] = UA
robots = {}
last_access = {}

def permitted(url):
    p = urlparse(url)
    origin = p.scheme + '://' + p.netloc
    if origin not in robots:
        rp = RobotFileParser()
        try:
            r = session.get(origin + '/robots.txt', timeout=10)
            if r.status_code in (401,403):
                robots[origin] = False
            elif r.status_code == 200:
                rp.parse(r.text.splitlines())
                robots[origin] = rp
            else:
                robots[origin] = True
        except requests.RequestException:
            robots[origin] = False
    rule = robots[origin]
    return rule if isinstance(rule, bool) else rule.can_fetch(UA, url)

def fetch(url):
    if urlparse(url).scheme != 'https' or not permitted(url):
        raise ValueError('robots_or_scheme_restricted')
    host = urlparse(url).netloc
    time.sleep(max(0, 0.8 - (time.monotonic() - last_access.get(host, 0))))
    for attempt in range(3):
        try:
            r = session.get(url, timeout=(12, 25))
            last_access[host] = time.monotonic()
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2 ** (attempt+1))
                continue
            r.raise_for_status()
            if len(r.content) > 8_000_000:
                raise ValueError('response_too_large')
            return BeautifulSoup(r.content, 'html.parser')
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(2 ** (attempt+1))

def date_value(text):
    m = re.search(r'(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\.?(?:\s*\([^)]*\))?(?:\s*(\d{1,2}):(\d{2}))?', text)
    if not m:
        return ''
    try:
        return datetime(*map(int, m.groups()[:3]), int(m[4] or 0), int(m[5] or 0), tzinfo=KST).isoformat()
    except ValueError:
        return ''

def parse_board(html, source):
    records = []
    for row in html.select(source['row']):
        a = row.select_one(source['title'])
        d = row.select_one(source['date'])
        if not a or not d:
            continue
        title = ' '.join(a.stripped_strings)
        if not title or title.startswith(('[공지]', '공지]')):
            continue
        date = date_value(d.get_text(' ', strip=True))
        href = a.get('href', '')
        if source['type'] == 'ebiz':
            # The public list exposes an internal ID in a JS handler. The list
            # remains the verified navigation URL until a detail adapter exists.
            m = re.search(r"doView\('([^']+)'", href)
            if not m:
                continue
            ident = 'ebiz:' + m[1]
            args = re.search(r"doView\('([^']+)','([^']+)'", href)
            if not args:
                continue
            url = urljoin(source['url'], '/bid/bidding.do') + '?' + urlencode({
                'cmd':'viewPublic','subcmd':'vwIndexOnPortal','rfqNo':args[1],'aspId':args[2]})
            agency = row.select_one('.subject')
            agency = agency.get_text(' ', strip=True) if agency else source['institution']
            cells = row.select('td')
            deadline = date_value(cells[3].get_text(' ', strip=True)) if len(cells)>3 else ''
            if agency and title.startswith(agency):
                title = title[len(agency):].strip()
        else:
            url = urljoin(source['url'], href)
            if not href or href.startswith('javascript:') or urlparse(url).netloc != urlparse(source['url']).netloc:
                continue
            ident = hashlib.sha256(url.encode()).hexdigest()[:20]
            agency = source['institution']
            deadline = ''
        records.append(dict(id=ident, revision='', title=title, agency=agency,
            demand=source['institution'], date=date, deadline=deadline, budget=None,
            estimated=None, kind='자체공고', method='', url=url, files=[],
            source=source['type'], source_id=source['id'], source_name=source['institution'],
            tasks='', eligibility='', preregistration='', proposal_url='',
            change='취소' if '취소' in title else ('변경 표시' if CANCEL.search(title) else '')))
    return records

def relevant(title):
    return bool(INCLUDE.search(title)) and not EXCLUDE.search(title)

def enrich(item):
    # Extract only explicitly labelled values. Unrecognised fields stay blank.
    soup = fetch(item['url'])
    item['files'] = []
    for a in soup.select('a[href]'):
        href = a.get('href','')
        label = a.get_text(' ', strip=True) or a.get('title','')
        if re.search(r'\.(pdf|hwp|hwpx|docx|zip)(?:\?|$)|[?&](?:mode=download|attachNo=)', href, re.I):
            url = urljoin(item['url'], href)
            if urlparse(url).scheme == 'https':
                item['files'].append({'name':label or '첨부문서','url':url})
    body = soup.get_text('\n', strip=True).replace('\xa0', ' ')
    lines = [x.strip() for x in body.splitlines() if x.strip()]
    # Only accept dates near explicit labels and within a plausible window.
    published = datetime.fromisoformat(item['date']) if item.get('date') else None
    for i, line in enumerate(lines):
        if re.search(r'(제안서\s*(?:제출\s*)?마감|제안서\s*제출기한)', line):
            candidate = date_value(' '.join(lines[i:i+2]))
            if candidate:
                d = datetime.fromisoformat(candidate)
                if not published or published.date() <= d.date() <= published.date()+timedelta(days=180):
                    item['proposal_deadline'] = candidate
        if re.search(r'(?:전자\s*\(가격\)\s*)?입찰(?:서)?\s*(?:접수|제출)?\s*마감', line):
            candidate = date_value(' '.join(lines[i:i+2]))
            if candidate:
                d = datetime.fromisoformat(candidate)
                if not published or published.date() <= d.date() <= published.date()+timedelta(days=180):
                    item['deadline'] = candidate
    m = re.search(r'(?:사업예산|사업금액|용역예정금액|기초금액)\s*[:：]?\s*(?:금\s*)?([\d,]+)\s*원', body)
    if m:
        item['budget'] = int(m[1].replace(',',''))
        item['budget_label'] = '원문 표기 금액'
    # Section headings often occupy a line by themselves. Preserve a short
    # excerpt for review instead of inferring a qualification from navigation.
    for field, pattern in [('eligibility', r'^\d*[.、 ]*입찰\s*참가\s*자격$'),
                           ('tasks', r'^\d*[.、 ]*(?:과업\s*내용|용역\s*범위)$')]:
        for i, line in enumerate(lines):
            if re.search(pattern, line):
                item[field] = ' '.join(lines[i+1:i+4])[:300]
                break
    item['detail_checked'] = True

def read_previous():
    # A missing file is expected on the first deployment. A network failure
    # must stop publication so that an incomplete snapshot cannot replace it.
    try:
        r = session.get(BASE+'data/monitor.json', params={'v':int(time.time())}, timeout=20)
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        data = r.json()
        if not isinstance(data.get('items'), list):
            raise ValueError('invalid_previous_snapshot')
        return data
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError('이전 수집 이력을 읽지 못해 배포를 중단합니다') from exc

def run():
    now = datetime.now(KST)
    sources = json.loads(Path('config/sources.json').read_text(encoding='utf-8'))
    previous = read_previous() or (json.loads(Path('data/seed.json').read_text(encoding='utf-8')) if Path('data/seed.json').exists() else {})
    stored = {x['id']:x for x in previous.get('items',[]) if x.get('id')}
    statuses = []
    for source in sources:
        status = {'id':source['id'],'name':source['institution'],'url':source['url'],'type':source['type']}
        try:
            soup = fetch(source['url'])
            if source['type'] == 's2b':
                if not soup.select('table'):
                    status.update(status='restricted', error='공개 목록 미제공 또는 로그인 필요')
                    statuses.append(status)
                    continue
                raise ValueError('s2b_parser_not_configured')
            rows = parse_board(soup, source)
            if not rows:
                raise ValueError('no_rows_parser_or_access_changed')
            candidates = [r for r in rows if relevant(r['title'])]
            detail_errors = 0
            for item in candidates:
                old = stored.get(item['id'])
                if old:
                    item['first_seen'] = old.get('first_seen', now.isoformat())
                    if old.get('title') != item['title'] or old.get('deadline') != item['deadline'] and item['deadline']:
                        item['previous_title'] = old.get('title','')
                        item['change'] = '내용 변경'
                    for k in ('files','tasks','eligibility','preregistration','budget','detail_checked','deadline','proposal_deadline'):
                        if not item.get(k) and old.get(k):
                            item[k] = old[k]
                else:
                    item['first_seen'] = now.isoformat()
                item['last_seen'] = now.isoformat()
                # Recheck public details to detect changes at the same URL.
                try:
                    enrich(item)
                    if old:
                        changed = [k for k in ('deadline','proposal_deadline','budget','files','tasks','eligibility')
                                   if old.get(k) != item.get(k) and item.get(k)]
                        if changed:
                            item['change'] = '상세 변경 확인'
                            item['changed_fields'] = changed
                except (requests.RequestException, ValueError):
                    detail_errors += 1
                    item['detail_checked'] = False
                stored[item['id']] = item
            status.update(status='ok', rows=len(rows), relevant=len(candidates), detail_errors=detail_errors)
        except (requests.RequestException, ValueError) as exc:
            status.update(status='error', error=type(exc).__name__ + ': ' + str(exc)[:100])
        statuses.append(status)
        print(source['id'], status['status'], status.get('rows',''), status.get('relevant',''), status.get('error',''))
    # Keep history for 90 days from last observation, including failed sources.
    cutoff = now - timedelta(days=90)
    def recent(x):
        try:
            return datetime.fromisoformat(x.get('last_seen', x.get('first_seen',''))) >= cutoff
        except (ValueError, TypeError):
            return False
    items = [x for x in stored.values() if recent(x)]
    grouped = {}
    for item in items:
        title = re.sub(r'^\s*(?:\[?(?:취소공고|재공고|정정공고|변경공고)\]?|\((?:취소공고|재공고|정정공고|변경공고)\))\s*', '', item['title'])
        key = (item.get('source_id'), item.get('agency'), re.sub(r'\s+', '', title).casefold())
        grouped.setdefault(key, []).append(item)
    items = []
    for group in grouped.values():
        group.sort(key=lambda x:(x.get('date',''),x.get('last_seen','')), reverse=True)
        newest = group[0]
        if len(group)>1:
            newest['change'] = '관련 정정·취소 이력 확인'
            newest['history'] = [{'title':g['title'],'date':g.get('date',''),'url':g['url']} for g in group[1:]]
        items.append(newest)
    state = {'updated':now.isoformat(), 'items':items, 'sources':statuses,
             'coverage':'등록된 게시판 첫 페이지 및 공개 목록 기준'}
    output = Path('_site')
    output.mkdir(exist_ok=True)
    (output/'data').mkdir(exist_ok=True)
    (output/'data/monitor.json').write_text(json.dumps(state,ensure_ascii=False),encoding='utf-8')
    path = output/'index.html'
    template = path.read_text(encoding='utf-8')
    g2b = embedded(template,'bid-data')
    # Previous fallback may already contain portal items.
    base = [x for x in g2b.get('items',[]) if not x.get('source_id')]
    g2b['items'] = base + items
    template = inject(template,'bid-data',g2b)
    template = inject(template,'source-data',state | {'items':[]})
    path.write_text(template,encoding='utf-8')

if __name__ == '__main__':
    run()
