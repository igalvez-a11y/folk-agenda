"""Importadores de agendas públicas. Cada función devuelve una foto completa de su fuente."""
import re
from datetime import datetime
from urllib.parse import urlencode, urlsplit
from concurrent.futures import ThreadPoolExecutor
from lxml import html
import yaml
from .common import TODAY,HORIZON,MADRID,clean,norm,DIAT,types_for,is_folk,find_town,town,fetch,event,url_ok,uid

MAD = 'https://datos.madrid.es/dataset/300107-0-agenda-actividades-eventos'
EUS = 'https://opendata.euskadi.eus/contenidos/ds_eventos/agenda_cultura_euskadi/es_kultura/adjuntos/kulturklik.geojson'
CYL = 'https://analisis.datosabiertos.jcyl.es/api/explore/v2.1/catalog/datasets/eventos-de-la-agenda-cultural-categorizados-y-geolocalizados/records'
GAL = 'https://www.cultura.gal/v1/axenda/eventos.json'
CIOFF = 'https://www.cioff.es/cioff-espana-eventos.html'
TRIKI = 'https://trikitixa.eus/agenda/'
CAT = 'https://analisi.transparenciacatalunya.cat/resource/rhpv-yr4f.json'


def madrid():
    data=fetch(MAD+'/resource/300107-5-agenda-actividades-eventos-json/download/300107-5-agenda-actividades-eventos-json.json')['@graph']
    for r in data:
        t=r['title'];s=r['dtstart'][:10];end=r.get('dtend',s)[:10];d=clean(r.get('description'));category=str(r.get('@type','')).split('/')[-1]
        if not is_folk(t,d,category) or re.search(r'\b(gospel|cine|cineclub|film|cortometraje|animacion estonia|cabaret|feria gastronomica)\b',norm(t+' '+category+' '+d)):continue
        # Las citas semanales y ciclos con días excluidos no son intervalos continuos.
        if s!=end and (r.get('days') or r.get('excluded-days') or 'festival' not in norm(t)):continue
        if not is_folk(t, '', category) and not re.search(r'\b(villancic[oa]s?|tradiciona[li]s?)\b', norm(t+' '+category)):
            continue
        coords=r.get('location') or {};words=t+' '+d
        yield event('mad:'+str(r['id']),t,s,r.get('link'),end=end,city='Madrid',venue=r.get('event-location'),time_text=r.get('time'),coords=(coords.get('latitude'),coords.get('longitude')),types=types_for(t),diatonic=bool(DIAT.search(norm(words))),free=True if str(r.get('free'))=='1' else None)


def euskadi():
    records=fetch(EUS)['features']
    for item in records:
        r=item['properties']; t=r.get('documentname','');category=clean(r.get('eventtype'))
        if r.get('eventcountryname',r.get('country'))!='España' or not is_folk(t,'',category) or re.search(r'\b(copla|folclorica|bertsolari txapelketa)\b', norm(t)):
            continue
        begin=datetime.strptime(r['eventstartdate'],'%d/%m/%Y').date();finish=datetime.strptime(r.get('eventenddate') or r['eventstartdate'],'%d/%m/%Y').date();u=r.get('physicalurl') or r.get('friendlyurl')
        if finish!=begin and not any(k in norm(t+' '+category) for k in ('festival','jaialdi','feria','encuentro')):continue
        coords=(item.get('geometry') or {}).get('coordinates') or []
        city=r.get('eventtownname') or r.get('municipality'); hour=clean(r.get('eventtimetable'))
        if not city: continue
        yield event('eus:'+uid(u or t),t,begin,u,end=finish,city=city,venue=r.get('placename'),time_text=hour if re.fullmatch(r'\d{1,2}:\d{2}',hour) else '',coords=coords[::-1] if len(coords)==2 else None,types=types_for(t+' '+category),diatonic=bool(DIAT.search(norm(t))))


def castilla():
    offset=0
    while True:
        data=fetch(CYL+'?'+urlencode({'where':f"fecha_fin >= date'{TODAY}' OR (fecha_fin IS NULL AND fecha_inicio >= date'{TODAY}')",'limit':100,'order_by':'id_evento','offset':offset})); rows=data['results']
        for r in rows:
            t=r['titulo'];d=clean(r.get('descripcion'));cat=clean(r.get('categoria'))+' '+clean(r.get('tematica'))
            if not is_folk(t,d,cat) or ('jazz' in norm(t) and not is_folk(t)):continue
            start=r.get('fecha_inicio');end=r.get('fecha_fin') or start
            if start!=end and 'festival' not in norm(t):continue
            p=r.get('posicion') or {}; price=norm(r.get('precio'))
            yield event('cyl:'+str(r['id_evento']),t,start,r.get('enlace_contenido'),end=end,city=r.get('nombre_localidad'),region='Castilla y León',venue=r.get('lugar_celebracion'),time_text=r.get('hora_inicio'),coords=(p.get('lat'),p.get('lon')),types=types_for(t+' '+cat),diatonic=bool(DIAT.search(norm(t+' '+d))),free=True if price in ('gratuito','gratuita','entrada libre','gratis') else None)
        offset+=len(rows)
        if offset>=data['total_count']:break
        if not rows or offset>=9900:raise ValueError('Paginación incompleta')


def galicia():
    seen=set()
    for term in ('folk','tradicional','foliada','gaita','pandeireta','diatónico'):
        page=1
        while True:
            d=fetch(GAL+'?'+urlencode({'idioma':'es','texto':term,'paxina':page}));rows=d['listaAxenda']
            for r in rows:
                if r['id'] in seen:continue
                place=r.get('lugarCelebracion') or {};coords=place.get('localizacion') or {};st=r.get('estado') or {};kind=(r.get('tipoEvento') or {}).get('nome','');t=r['titulo'];sub=clean(r.get('entrada'))
                if r.get('eventoOnline') or not is_folk(t,sub+' '+kind,kind):continue
                status=norm(st.get('chave'))
                if status in ('cancelled','postponed'):continue
                seen.add(r['id']);dates=r['data'];start=dates['dataInicio'];end=dates.get('dataFin') or start
                if start[:10]!=end[:10] and 'festival' not in norm(t+' '+kind):continue
                tm=start[11:16] if len(start)>15 and start[11:16]!='00:00' else ''
                yield event('gal:'+str(r['id']),t,start,r.get('url'),end=end,city=(place.get('concello') or {}).get('nome'),region='Galicia',venue=place.get('nome'),coords=(coords.get('latitude'),coords.get('lonxitude')),time_text=tm,types=types_for(t+' '+kind),diatonic=bool(DIAT.search(norm(t+' '+sub))))
            if page*d['elementosPorPaxina']>=d['totalResultados']:break
            if not rows or page>=100:raise ValueError('Paginación incompleta')
            page+=1


def tree(url):return html.fromstring(fetch(url,as_json=False),parser=html.HTMLParser(encoding='UTF-8'))

def trikitixa():
    doc=tree(TRIKI); articles=doc.xpath('//article[contains(@class,"mec-event-article")]')
    if not articles and not doc.xpath('//*[contains(@class,"mec-")]'):raise ValueError('Calendario no reconocido')
    for a in articles:
        group=re.search(r'mec-toggle-(\d{4})(\d{2})-',a.get('class','')); day=a.xpath('string(.//div[contains(@class,"mec-event-date")]/span[1])'); links=a.xpath('.//h4[contains(@class,"mec-event-title")]/a');city=a.xpath('string(.//*[contains(@class,"mec-event-loc-place")])')
        if not (group and day.strip().isdigit() and links):continue
        start='{}-{}-{:02d}'.format(group[1],group[2],int(day));link=links[0];title=clean(link.text_content()); u=link.get('href');loc=town(city) or find_town([city],'País Vasco')
        # La agenda de la asociación también anuncia presentaciones editoriales.
        if re.search(r'\bliburu\w* aurkezpen\w*\b', norm(title)):
            continue
        if loc:yield event('triki:'+uid(u),title,start,u,location=loc,types=types_for(title,'Encuentro'),diatonic=bool(DIAT.search(norm(title))))


MONTHS='enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre'.split()
def span(cell, year):
    pieces=re.fullmatch(r'(\d{1,2})(?: de ([a-z]+))? (?:al|a) (\d{1,2}) de ([a-z]+)',norm(cell))
    if not pieces:return None
    a,ma,b,mb=pieces.groups();ma=ma or mb
    if ma not in MONTHS or mb not in MONTHS: return None
    return f'{year}-{MONTHS.index(ma)+1:02d}-{int(a):02d}',f'{year}-{MONTHS.index(mb)+1:02d}-{int(b):02d}'

def cioff():
    doc=tree(CIOFF); tables=[t for t in doc.xpath('//table') if 'festivales' in norm(t.xpath('string(.//tr[1])'))]
    if not tables:raise ValueError('Tabla de ediciones no disponible')
    for table in tables:
        rows=table.xpath('.//tr');headers=[clean(c.text_content()) for c in rows[0].xpath('./th|./td')]
        for row in rows[1:]:
            cells=[clean(c.text_content()) for c in row.xpath('./td|./th')]
            if not cells:continue
            title=cells[0];matches=[('cidade de a coruna','A Coruña'),('segura cieza','Cieza'),('la esteva','Segovia'),('dos hermanas','Dos Hermanas'),('pirineos jaca','Jaca'),('villa de ingenio','Ingenio'),('valle de mena','Valle de Mena')]
            specific=next((city for hint,city in matches if hint in norm(title)),None)
            loc=town(specific,'Región de Murcia' if specific=='Cieza' else '') if specific else find_town([title])
            if not loc:continue
            for year,cell in zip(headers[1:],cells[1:]):
                if not year.isdigit() or not cell:continue
                # El organizador de Jaca rectificó el cierre de la edición 2027.
                if loc[0]=='Jaca' and year=='2027':continue
                dates=span(cell,year)
                if dates:yield event('cioff:'+uid(title+year),title,dates[0],CIOFF,end=dates[1],location=loc,types=['Encuentro' if 'encuentro' in norm(title) else 'Festival'])


def dancelist():
    listing=fetch('https://api.github.com/repos/qwandor/dancelist-data/contents/events/spain')
    prefix = 'https://raw.githubusercontent.com/qwandor/dancelist-data/main/events/spain/'
    links = [r['download_url'] for r in listing if str(r.get('download_url', '')).startswith(prefix) and r['name'].endswith('.yaml')]
    if not links:raise ValueError('Índice de España no disponible')
    def load(u):return yaml.safe_load(fetch(u,as_json=False))['events']
    with ThreadPoolExecutor(max_workers=4) as pool:
        for records in pool.map(load,links):
            for r in records:
                if r.get('country')!='Spain' or r.get('cancelled') or r.get('status')=='cancelled':continue
                start=str(r.get('start') or r.get('start_date') or '');end=str(r.get('end') or r.get('end_date') or start);links=r.get('links') or [];u=next((v for v in links if isinstance(v,str) and url_ok(v)),None)
                if not u or len(start)<10 or urlsplit(u).hostname == 'calendari.femudatraca.cat':continue
                t=r['name']; city=r.get('city','');types=types_for(t,'Baile');
                if 'folkestoltes' in norm(t) and urlsplit(u).hostname in {'qrambla.cat', 'www.qrambla.cat'}:
                    city = 'Salt'
                if r.get('workshop') and 'Taller' not in types:types.append('Taller')
                yield event('dl:'+uid(t+start+city),t,start,u,end=end,city=city,types=types,time_text=start[11:16],diatonic=bool(DIAT.search(norm(t+' '+clean(r.get('details'))))))


def catalunya():
    conditions = " OR ".join(
        f"lower(descripcio) like '%{term}%'"
        for term in ('diatònic', 'acordeón diatónico', 'música folk', 'ball folk', 'música tradicional')
    )
    for offset in range(0, 1000, 100):
        rows = fetch(CAT + '?' + urlencode({
            '$where': f"data_fi >= '{TODAY}T00:00:00' and ({conditions})",
            '$order': 'data_inici, codi', '$limit': 100, '$offset': offset,
        }))
        for row in rows:
            title = clean(row.get('denominaci'))
            start = str(row.get('data_inici') or '')[:10]
            end = str(row.get('data_fi') or start)[:10]
            details = clean(row.get('descripcio'))
            categories = clean(row.get('tags_categor_es'))
            if not start or not is_folk(title, details, categories):
                continue
            if not is_folk(title) and not re.search(r'\b(concert\w*|taller\w*|festival\w*|ball\w*|mostra|trobada)\b', norm(title+' '+categories)):
                continue
            if end != start and 'festival' not in norm(title+' '+categories):
                continue
            public_path = str(row.get('url') or '')
            if public_path.startswith('/'):
                public_path = 'https://agenda.cultura.gencat.cat' + public_path
            yield event(
                'cat:' + str(row.get('codi', uid(title+start))), title, start, public_path, end=end,
                city=str(row.get('municipi') or '').rsplit('/', 1)[-1].replace('-', ' '),
                region='Cataluña', venue=row.get('espai'),
                coords=(row.get('latitud'), row.get('longitud')), types=types_for(title+' '+categories),
                diatonic=bool(DIAT.search(norm(title+' '+details))),
            )
        if len(rows) < 100:
            return
    raise ValueError('Paginación incompleta')


SOURCES={
 'cat':('Agenda Cultural de Cataluña','https://agenda.cultura.gencat.cat/','Programación cultural de la Generalitat.',catalunya),
 'triki':('Trikitixa Elkartea',TRIKI,'Agenda de la asociación vasca de trikitixa.',trikitixa),
 'cioff':('CIOFF España',CIOFF,'Calendario estatal de festivales internacionales de folclore.',cioff),
 'dl':('Dancelist · España','https://github.com/qwandor/dancelist-data/tree/main/events/spain','Bailes y festivales participativos de ámbito estatal.',dancelist),
 'eus':('Kulturklik','https://www.kulturklik.euskadi.eus/','Agenda cultural del Gobierno Vasco.',euskadi),
 'mad':('Agenda de Madrid',MAD,'Datos abiertos del Ayuntamiento de Madrid · CC BY 4.0.',madrid),
 'cyl':('Agenda de Castilla y León','https://analisis.datosabiertos.jcyl.es/explore/dataset/eventos-de-la-agenda-cultural-categorizados-y-geolocalizados/','Programación cultural de la Junta de Castilla y León · CC BY 4.0.',castilla),
 'gal':('Axenda de Cultura','https://www.cultura.gal/es/agenda','Agenda cultural de la Xunta de Galicia · CC BY-SA 4.0.',galicia),
}
