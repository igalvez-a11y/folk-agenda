"""Normalización de fichas y nomenclátor municipal del IGN."""
import gzip
import hashlib
import html
import json
import re
import time
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
MADRID = ZoneInfo('Europe/Madrid')
TODAY = datetime.now(MADRID).date()
HORIZON = TODAY + timedelta(days=550)
with gzip.open(ROOT / 'municipal_centres.json.gz', 'rt', encoding='utf-8') as file:
    GAZ = json.load(file)

def clean(x):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', str(x or ''))).split())

def norm(x):
    s = ''.join(c for c in unicodedata.normalize('NFKD', clean(x).casefold()) if not unicodedata.combining(c))
    return ' '.join(re.findall(r'[a-z0-9]+', s))

CITIES = defaultdict(list)
for name, code, lat, lon in GAZ['cities']:
    province, region = GAZ['provinces'][code]
    for alias in {name, *name.split('/')}:
        CITIES[norm(alias)].append((name, province, region, lat, lon))
        if ', ' in alias:
            core, article = alias.rsplit(', ', 1)
            CITIES[norm(article+' '+core)].append((name, province, region, lat, lon))
for alias, canonical in {'Donostia':'Donostia/San Sebastián','Iruña':'Pamplona/Iruña','Algorta':'Getxo','Xixón':'Gijón','Vitoria':'Vitoria-Gasteiz','Las Palmas':'Las Palmas de Gran Canaria','Palma de Mallorca':'Palma','La Coruña':'A Coruña'}.items():
    if CITIES.get(norm(canonical)): CITIES[norm(alias)] = CITIES[norm(canonical)]

def town(s, region=''):
    found = set(CITIES.get(norm(s), []))
    if region: found = {r for r in found if r[2] == region}
    return next(iter(found)) if len(found)==1 else None

def find_town(fields, region=''):
    for field in fields:
        direct = town(field, region)
        if direct: return direct
    for field in fields:
        for part in reversed(re.split(r'[,;()·|:]', clean(field))):
            part = re.sub(r'\b\d{5}\b', '', part).strip()
            direct = town(part, region)
            if direct: return direct
        words = norm(field).split()
        for size in range(min(7,len(words)),0,-1):
            for i in range(len(words)-size,-1,-1):
                chunk=' '.join(words[i:i+size]); candidate=town(chunk, region)
                if candidate and len(chunk)>=4: return candidate
    return None

DIAT = re.compile(r'\b(triki(?:ti)?x[a-z]*|trikiti[a-z]*|soinu txiki[a-z]*|diatonic[a-z]*|diatonik[a-z]*|melodeon|organetto)\b')
FOLK = re.compile(r'\b(folk(?:s|lore|loric[a-z]*|lor[e]?|klore|bal)?|folclor[a-z]*|balfolk|ball folk|bal folk|ball de bot|musica(?:s)? (?:de (?:raiz|arrel)|tradicional(?:es)?|d arrel|tradiciona[li]s?)|musica popular vasca|euskal dantza[a-z]*|dantza (?:tradizional[a-z]*|plaza)|foliada[a-z]*|pandeiret[a-z]*|gaiter[a-z]*|gaita[s]?|dulzain[a-z]*|grallers?|cobla|sardana[a-z]*|cant d estil|jota(?:s)? (?:aragonesa|navarra|castellana|cantada)|gala de jota|verdiales|zambomb[a-z]*|cuadrillas de [a-z]+|rondall[a-z]*|musica celta|cantabron|bertsolar[a-z]*)\b')
EXCLUDED = re.compile(r'\b(exposicion|exposicio|cuentacuentos|narracion oral|pelicula|filmoteca|conferencia|presentacion de(?:l| un)? libro|libroforum)\b')

def is_folk(title, detail='', category=''):
    if EXCLUDED.search(norm(title+' '+category)) or re.search(r'\b(?:romeria\w*|erromeria\w*)\b', norm(title)):
        return False
    words=norm(title+' '+detail)
    return bool(DIAT.search(words) or FOLK.search(words))

def types_for(text, fallback='Concierto'):
    words=norm(text); result=[]
    for kind,pattern in [('Feria',r'\b(fira|feria|feira)\b'),('Festival',r'\b(festival|festibala|jaialdi\w*|festibal\w*)'),('Taller',r'\b(taller\w*|curso|curs|obradoiro|ikastaro\w*|workshop|talhier)\b'),('Encuentro',r'\b(eguna|aplec|trobada|encuentro|foliada\w*|encontro|topaketa\w*|zambomb[a-z]*|jama?|vermut|quedada)\b'),('Baile',r'\b(ball|baile|balfolk|bal folk|ballada|ballades|sardanes|sardanas|sarau)\b'),('Concierto',r'\b(concert\w*|concierto\w*|kontzertu\w*|recital)\b')]:
        if re.search(pattern,words): result.append(kind)
    return result or [fallback]

def url_ok(url):
    parts=urlsplit(str(url or ''))
    return parts.scheme in ('https','http') and bool(parts.hostname) and not parts.username

def fetch(url, *, as_json=True):
    for attempt in range(2):
        try:
            req=Request(url,headers={'User-Agent':'FolkAgendaEspana/1.0 (public cultural event calendar)','Accept':'application/json, text/html, */*'})
            with urlopen(req, timeout=12) as response:
                body=response.read(34_000_001)
            if len(body)>34_000_000: raise ValueError('Respuesta demasiado grande')
            return json.loads(body) if as_json else body
        except Exception:
            if attempt==1: raise
            time.sleep(1+attempt)

def event(key, title, start, url, *, end=None, city='', region='', venue='', time_text='', coords=None, location=None, types=None, diatonic=False, free=None, note='', status='', source_name='', precision='recinto'):
    start=str(start or '')[:10];end=str(end or start)[:10]
    first=date.fromisoformat(start);last=date.fromisoformat(end)
    if (last < TODAY or first > HORIZON or last < first or not clean(title) or not url_ok(url)
            or re.search(r'\b(?:romeria\w*|erromeria\w*)\b', norm(title))):
        return None
    loc=location or town(city,region)
    if not loc: return None  # Solo se publican localidades identificadas de España.
    name,province,region,lat,lon=loc; kind='municipio'
    if coords and len(coords)==2:
        try:
            a,b=map(float,coords)
            # Rechaza 0,0, ejes invertidos o coordenadas distantes del municipio indicado.
            if abs(a-lat)<0.48 and abs(b-lon)<0.65: lat,lon,kind=a,b,precision
        except (ValueError,TypeError): pass
    return {'id':str(key),'title':clean(title),'start':start,'end':end,'time':clean(time_text),'city':name,'region':region,'province':province,'venue':clean(venue),'lat':round(lat,5),'lon':round(lon,5),'precision':kind,'types':types or types_for(title),'diatonic':bool(diatonic),'free':free,'note':clean(note),'status':status,'source':source_name,'url':str(url).strip()}

def uid(s): return hashlib.sha256(s.encode()).hexdigest()[:14]
