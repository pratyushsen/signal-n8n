"""Company-to-goals pipeline. No model or API key required."""
import csv, hashlib, json, re, sys
from datetime import datetime, timezone
from urllib.parse import quote
import pypdfium2 as pdf
from lxml import html
from sources import resolve, fetch, normalize, ROOT

def clean(t):
    return ' '.join(t.replace('\ufffe','-').replace('\xad','').replace('‑','-').split())

def read(data):
    if data.startswith(b'%PDF'):
        with pdf.PdfDocument(data) as doc:
            pages={}
            for i in range(len(doc)):
                p=doc[i]
                t=p.get_textpage()
                try:
                    pages[i+1]=clean(t.get_text_range())
                finally: t.close()
                p.close()
        return pages,'pdf'
    tree=html.fromstring(data.decode('utf-8','replace'))
    for node in tree.xpath('//script|//style|//nav|//footer|//noscript'):
        node.drop_tree()
    return {1:clean(' '.join(tree.itertext()))},'html'

def check_report(pages,company,year):
    intro=' '.join(list(pages.values())[:10])[:32000]
    if len(intro)<250:raise ValueError('Unreadable report. Check access or OCR.')
    compact=lambda s: re.sub('[^a-z0-9]','',s.lower())
    if compact(normalize(company)) not in compact(intro):
        raise ValueError('Company identity not present in report introduction.')
    pattern=rf'(?:{year}\b|{year-1}\s*[-–/]\s*{year%100:02}\b)'
    if not re.search(r'annual report|form 10[- ]?k|form 20[- ]?f',intro,re.I) or not re.search(pattern,intro):
        raise ValueError('Report type or year mismatch. Check the index against the document.')
    if not (re.search(r'(?:annual report|form 10[- ]?k|form 20[- ]?f).{0,175}?'+pattern,intro[:5000],re.I)
            or re.search(pattern+r'.{0,100}?annual report',intro[:5000],re.I)
            or re.search(r'(?:year ended|fiscal year ending).{0,50}?'+pattern,intro[:5000],re.I)):
        raise ValueError('Reporting period unclear on cover. Review required.')

DATE=r'(?:20\d{2}(?:\s*[-–/]\s*\d{2,4})?)'
DUE=re.compile(r'\b(?:by|before|through|in|for)\s+(?:the end of |fiscal year |FY\s*|F\.Y\. )?('+DATE+r')\b',re.I)
CUE=re.compile(r"\b(?:we (?:have )?(?:aim|plan|intend|target|seek|commit|aspire|set|announced goals|will)|our (?:goal|target|ambition|commitment|objective)|(?:the |your )?company(?:’s|\x27s)? (?:aims|plans|intends|targets|commitment)|(?:medium-term |long-term )?(?:objective|aspiration) of (?:scaling|building|increasing|reducing)|initiatives are underway to|commitment to achieve|targeting revenues|goal of (?:reducing|increasing))\b",re.I)
EXCLUDE=re.compile(r'\b(?:abandoned|achieved|exceeded|missed|withdrew|withdrawn|no longer|not expect|not intend|cancelled|government|national target|industry forecast|prior target|met our|did not|failed to|may not|unlikely|not committed|previously|revised down|litigation|adverse outcomes|defend|damages|lawsuits?|not a target|no plans)\b',re.I)
VALUE=re.compile(r'(?<![\d.])(?P<qual>at least |up to |more than |over |around |nearly |approximately |about |less than )?(?P<currency>USD |INR |₹|\$|€|£)?\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>%|(?:percent(?:age points)?|basis points|million|billion|trillion|crore|lakh|times|x|counters|stores|locations|units|vehicles|homes|customers|employees|sites|GW|MW|GWh|TWh|MMTPA|MMTOE|tonnes|tons|barrels)\b)',re.I)
ZERO=re.compile(r'net[- ]zero(?: operational)?(?: (?:GHG|carbon))?(?: emissions)?|zero waste|carbon neutral(?:ity)?',re.I)
def number(v):
    n=float(v.replace(',',''))
    return int(n) if n.is_integer() else n

def parse(text,year):
    for sentence in re.split(r'(?<!F\.Y\.)(?<!U\.S\.)(?<=[.!?])\s+(?=[A-Z0-9])',text):
        if len(sentence)>950 or EXCLUDE.search(sentence):continue
        cue=CUE.search(sentence)
        if not cue:continue
        body=sentence[cue.start():]
        # Avoid binding targets to an earlier year or a different quantified clause.
        due=DUE.findall(body)
        if re.search(r'\b(?:increased|decreased|grew|rose|fell|improved|recorded|declined|amounted|paid|incurred|resulted|compared to the prior year)\b',body,re.I):continue
        if len(set(due))>1 or (due and int(due[0][:4])<=year and len(due[0])==4):continue
        horizon=due[0] if due else ('medium term' if re.search('medium[ -]term',body,re.I) else None)
        matches=list(VALUE.finditer(body))
        if not matches:
            zero=ZERO.search(body)
            if zero and due:
                yield zero[0],0,zero[0],None,horizon,'stated',sentence
            continue
        for m in matches:
            prefix=body[:m.start()].strip()
            if re.search(r'\b(?:from|baseline|currently|between|was|were|already|reached)\s*$',prefix,re.I): continue
            if len(prefix)>180 or not re.search(r'(?:\b(?:by|of|to|reach|at|achieve|exceed|add|open|install|invest|save|deliver|generate|plant|target|sell|build|using|source|is)|revenues of)$',prefix,re.I): continue
            if re.match(r'\s*(?:[-–]|to )\s*\d',body[m.end():]) or re.search(r'\d+\s*[-–]$',prefix):continue
            if re.search(r'\b(?:and reduce|and increase)\b',prefix,re.I) and len(matches)>1 and m==matches[0]:continue
            unit=((m['currency'] or '').strip()+' '+m['unit']).strip()
            baseline=None
            for b in matches:
                if b!=m and re.search(r'\bfrom\s*$',body[:b.start()],re.I) and b['unit'].lower()==m['unit'].lower() and b['currency']==m['currency']:
                    baseline=number(b['num'])
            label=re.split(r'\b(?:and |while )(?=reduce|increase|grow|expand)',prefix,flags=re.I)[-1]
            label=re.sub(r'^.*?\b(?:aims? to |objective of |initiatives are underway to |target of |plan to |goal is to )','',label,flags=re.I)
            label=re.sub(r' from (?:around )?[\d,.]+ ?(?:%|\w+)(?: currently)?(?= to$)|\s+(?:by|to|of|at)$','',label).strip()
            if not label:label=body[:150]
            yield label,number(m['num']),unit,baseline,horizon,(m['qual'] or 'stated').strip(),sentence
    # Flattened cost-target charts sometimes place a shared deadline after all rows.
    for chart in re.finditer(r'Cost Leadership: Target by ('+DATE+')',text,re.I):
        section=text[max(0,chart.start()-700):chart.start()]
        for row in re.finditer(r'(\d+(?:\.\d+)?)% ([\w &/-]{2,48}?(?:cost|OpEx) reduction)(?: - [A-Z, &]+(?= Network))?',section):
            if int(chart[1][:4])>=year:
                yield row[0].split('% ',1)[1],number(row[1]),'%',None,chart[1],'chart target',row[0]+' | '+chart[0]

def verify(row,pages,year):
    text=pages[row['pdf_page'] or 1]
    expected=tuple(row[k] for k in ('metric','target','unit','baseline','horizon','qualifier','evidence'))
    if row['horizon'] and row['horizon']!='medium term' and row['horizon'] not in row['evidence']:
        return False
    values={number(m['num']) for m in VALUE.finditer(row['evidence'])}
    if row['target'] not in values and not (row['target']==0 and ZERO.search(row['evidence'])):
        return False
    if row['baseline'] is not None and row['baseline'] not in values:return False
    return all(part in text for part in row['evidence'].split(' | ')) and expected in parse(text,year)

def extract(pages,kind,info):
    seen=set()
    for page,text in pages.items():
        if not re.search('goal|target|aim|objective|aspiration|commit|we (?:will|plan|intend)|initiatives are underway',text,re.I): continue
        for fields in parse(text,info['year']):
            metric,value,unit,baseline,horizon,qual,evidence=fields
            key=(re.sub(r'(^reduce |s$| reduction$)','',metric.lower()).removesuffix('s'),value,unit,horizon)
            if key in seen:continue
            fragment='#page='+str(page) if kind=='pdf' else '#:~:text='+quote(evidence,safe='')
            row=dict(goal_id=info['sha256'][:10]+'-'+str(len(seen)+1),company=info['company'],
                report_year=info['year'],metric=metric,target=value,unit=unit,baseline=baseline,
                horizon=horizon,qualifier=qual,evidence=evidence,pdf_page=page if kind=='pdf' else None,
                source_url=info['url']+fragment,source_sha256=info['sha256'],status='source_matched',
                report_basis=info['basis'])
            if verify(row,pages,info['year']):
                seen.add(key)
                yield row

def run(query,log=print,on_document=None):
    log('Resolving issuer and comparing dated reports')
    company,year,url,index,basis=resolve(query)
    log(f'{company} · {year} · {basis}')
    log('Downloading report and checking its cover')
    data,url=fetch(url)
    pages,kind=read(data)
    check_report(pages,company,year)
    digest=hashlib.sha256(data).hexdigest()
    info=dict(company=company,year=year,url=url,index=index,basis=basis,sha256=digest,
              checked=datetime.now(timezone.utc).isoformat(),format=kind,
              pages=len(pages) if kind=='pdf' else None,blank_pages=sum(not t for t in pages.values()))
    log(f"Checking targets against {len(pages)} PDF pages" if kind=='pdf' else 'Checking targets against HTML text')
    rows=list(extract(pages,kind,info))
    info['goals']=rows
    if on_document is not None: on_document(info,pages)
    out=ROOT/'runs'/digest[:16]
    out.mkdir(exist_ok=True,parents=True)
    (out/'report.json').write_text(json.dumps(info,indent=2,ensure_ascii=False))
    (out/'goals.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False))
    with (out/'goals.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else ['company','metric','target','unit','evidence'])
        w.writeheader()
        for row in rows:
            w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in row.items()})
    log(f'{len(rows)} source matches · {out}')
    return info

if __name__=='__main__':
    try:run(' '.join(sys.argv[1:]) or input('Company or domain: '))
    except ValueError as e:sys.exit(str(e))
