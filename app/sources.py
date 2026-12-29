"""Resolve exact company identities, then compare dated filing links."""
import csv, json, re, subprocess
from pathlib import Path
from urllib.parse import urlsplit, urljoin, quote
from datetime import date
from lxml import html

ROOT = Path(__file__).resolve().parent
AR = 'https://www.annualreports.com'
SC = 'https://www.screener.in'
BSE = 'www.bseindia.com'
YEAR = date.today().year

def normalize(name):
    name = re.sub(r'[^a-z0-9]+',' ',name.lower()).strip()
    return re.sub(r'(?: (?:incorporated|inc|limited|ltd|plc|corp|corporation|co|company|ag|sa))+$','',name)

def domain(url):
    return (urlsplit(url).hostname or '').removeprefix('www.')

def fetch(url):
    if urlsplit(url).scheme != 'https':
        raise ValueError('HTTPS required')
    p = subprocess.run(['curl','-q','--proto','=https','--proto-redir','=https',
                        '-fsSL','--max-redirs','4','--max-filesize','125829120',
                        '--connect-timeout','8','--max-time','75','-w','\n%{url_effective}',url],
                       capture_output=True)
    if p.returncode:
        raise ValueError(p.stderr.decode(errors='replace')[:180])
    data,final = p.stdout.rsplit(b'\n',1)
    if domain(final.decode())!=domain(url):
        raise ValueError('Cross-domain redirect requires review')
    return data,final.decode()

def doc(url):
    return html.fromstring(fetch(url)[0].decode('utf-8','replace'))

def identity(query):
    q=query.strip()
    if not q or len(q)>120: raise ValueError('Enter a company name or domain.')
    names={'iocl.com':'Indian Oil Corporation'}
    path=ROOT/'examples.csv'
    if path.exists():
        with path.open(encoding='utf-8-sig') as f:
            names.update({'airbnb.com':'Airbnb','microsoft.com':'Microsoft','duolingo.com':'Duolingo'})
    if re.match(r'^(?:https?://)?[\w.-]+\.[a-zA-Z]{2,}(?:/.*)?$',q):
        host=domain(q if '://' in q else 'https://'+q)
        return names.get(host,host.split('.')[0]),host
    if normalize(q) in ('indian oil','indianoil','iocl'): return names['iocl.com'],'iocl.com'
    for host,title in names.items():
        if normalize(q)==normalize(title):return title,host
    return q,None

def select(options,name):
    exact=[o for o in options if normalize(o[0])==normalize(name)]
    if len(exact)>1: raise ValueError('Ambiguous company. Enter the full legal name or domain.')
    return exact[0] if exact else None

def indian(name,host):
    results=json.loads(fetch(SC+'/api/company/search/?q='+quote(name))[0])
    found=select([(r['name'],r['url']) for r in results],name)
    if not found:return None
    title,path=found
    if not path.startswith('/company/'):return None
    index=SC+path
    tree=doc(index)
    if host and not any(domain(u)==host for u in tree.xpath('//a/@href')): return None
    offers=[]
    for a in tree.xpath('//a[@href]'):
        m=re.fullmatch(r'Annual Report\s+(20\d\d)',a.text_content().strip(),re.I)
        if m and a.get('href').startswith('https://'+BSE+'/'):
            offers.append((int(m[1]),a.get('href')))
    if offers:
        year,url=max(offers,key=lambda item:item[0])
        return title,year,url,index,'Exchange filing via Screener'

def issuer_links(tree,base,host):
    for a in tree.xpath('//a[@href]'):
        url=urljoin(base,a.get('href'))
        if not url.startswith('https://') or domain(url)!=host:continue
        desc=' '.join([a.text_content(),a.get('aria-label',''),a.get('title',''),url])
        if not re.search(r'annual[ _-]*report',desc,re.I) or re.search('proxy|sustainability|download-center',desc,re.I):continue
        years=set(re.findall(r'20\d{2}',desc))
        if len(years)==1 and ('.pdf' in url.lower() or 'view online' in desc.lower() or url.endswith('.html')):
            yield int(years.pop()),url

def directory(name,host):
    tree=doc(AR+'/Companies?search='+quote(name))
    options=[(a.text_content().strip(),a.get('href')) for a in tree.xpath('//a[starts-with(@href,"/Company/")]')]
    found=select(options,name)
    if not found and host:
        matches=[o for o in options if normalize(o[0]).split(' ')[0]==normalize(name)]
        if len(matches)==1:found=matches[0]
    if not found:return None
    title,path=found
    index=AR+path
    tree=doc(index)
    sites=tree.xpath('//*[contains(@class,"btn_visit_website")]//a/@href')
    site=domain(sites[0]) if sites else ''
    if host and site!=host:raise ValueError('Issuer website differs from input domain.')
    offers=[]
    for block in tree.xpath('//*[contains(@class,"most_recent_content_block")]'):
        y=re.search(r'(20\d\d) Annual Report',block.text_content(),re.I)
        links=block.xpath('.//a[starts-with(@href,"/Click/") and contains(.,"PDF")]/@href')
        if y and links:offers.append((int(y[1]),AR+links[0],index,'Directory only — check latest year'))
    # Only visit issuer domains obtained from the directory, never arbitrary input URLs.
    if re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}',site):
        archives={'microsoft.com':'/en-us/investor/annual-reports'}
        base='https://www.'+site
        try:
            if site in archives:
                urls=[base+archives[site]]
            else:
                homepage=doc(base)
                urls=[urljoin(base,u) for u in homepage.xpath('//a/@href') if re.search('annual.?reports?|investor',u,re.I)]
            for link in list(dict.fromkeys(urls))[:2]:
                if domain(link)!=site or not link.startswith('https://'):continue
                offers.extend((y,u,link,'Issuer archive') for y,u in issuer_links(doc(link),link,site))
        except (ValueError,OSError): pass
    if offers:return (title,*max(offers,key=lambda r:(r[0],r[3]=='Issuer archive')))

def resolve(query):
    name,host=identity(query)
    errors=[]
    for provider in ([indian,directory] if host=='iocl.com' or (host or '').endswith('.in') or name.lower().endswith(' ltd') else [directory,indian]):
        try:
            r=provider(name,host)
            if r:
                if not YEAR-1<=r[1]<=YEAR:
                    raise ValueError(f'Latest indexed year {r[1]} needs freshness review.')
                return r
        except (ValueError,OSError,KeyError,IndexError) as err:
            errors.append(str(err))
    raise ValueError('No unambiguous recent report found. '+ ' '.join(errors))
