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
def main():
    url=os.environ.get('MICE_RSS_URL','').strip()
    if not url: raise ValueError('MICE_RSS_URL secret is missing')
    p=urlparse(url)
    if p.scheme!='https' or p.hostname!='www.google.com' or not p.path.startswith('/alerts/feeds/'):
        raise ValueError('Use a Google Alerts HTTPS feed URL')
    with urlopen(Request(url,headers={'User-Agent':'EduMiceRSS/1.0'}),timeout=30) as r:
        data=r.read(2_000_001)
    if len(data)>2_000_000: raise ValueError('Feed too large')
    items=parse_feed(data)
    payload=json.dumps({'updated':datetime.now(timezone.utc).isoformat(),'items':items},ensure_ascii=False).replace('<','\\u003c')
    template=Path('index.html').read_text(encoding='utf-8')
    pattern=r'(<script id="news-data" type="application/json">).*?(</script>)'
    output,n=re.subn(pattern,lambda m:m[1]+payload+m[2],template,flags=re.S)
    if n!=1: raise ValueError('Upload the RSS-ready index.html first')
    Path('_site').mkdir(exist_ok=True)
    Path('_site/index.html').write_text(output,encoding='utf-8')
    print(f'RSS fetched successfully: {len(items)} unique items. Site built.')
if __name__=='__main__':
    try: main()
    except Exception as e:
        # Do not print feed URLs or remote error bodies to public logs.
        print('News build failed ('+type(e).__name__+'). Check RSS secret and network. Existing deployed site stays unchanged.',file=sys.stderr)
        sys.exit(1)
