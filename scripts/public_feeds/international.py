"""Public folk calendars for France and Portugal."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from functools import lru_cache
import json
import re
from urllib.parse import quote, urlencode, urljoin, urlsplit
from zoneinfo import ZoneInfo

from icalendar import Calendar
from lxml import html

from .common import DIAT, HORIZON, TODAY, clean, event, fetch, norm, types_for, uid, url_ok

OPEN_AGENDA = 'https://openagenda.com/fr/agendatrad'
OPEN_DATA = (
    'https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/'
    'evenements-publics-openagenda/records'
)
TAMM = 'https://tamm-kreiz.bzh/agenda'
CNIMA = 'https://www.cnima.com/agenda'
DIATO_TRAD = 'https://www.diatotrad.fr/programme-detaille'
TRADBALLS = 'https://hapsy.co/o/tradballs-568'
FOLK_LISBOA = 'https://linktr.ee/folklisboa'
PORTUGAL_ICAL = 'https://calendar.google.com/calendar/ical/europeias.agenda%40gmail.com/public/basic.ics'
FMM = 'https://www.fmmsines.pt/'
PARIS = ZoneInfo('Europe/Paris')
LISBON = ZoneInfo('Europe/Lisbon')
MONTHS_FR = 'janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre'.split()
MONTHS_PT = 'janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro'.split()
PORTUGAL_ALIASES = {'lisbon': 'Lisboa', 'oporto': 'Porto', 'trafaria': 'Almada', 'carnide': 'Lisboa',
                    'janeiro de cima': 'Fundão'}
PORTUGAL_VENUES = {
    'teatro da luz': 'Lisboa', 'fabrica braco de prata': 'Lisboa', 'fabrica do braco de prata': 'Lisboa',
    'biblioteca municipal de palmela': 'Palmela', 'centro norton de matos': 'Coimbra',
    'praia fluvial de janeiro de cima': 'Janeiro de Cima', 'recreios desportivos da trafaria': 'Trafaria',
    'bombeiros voluntarios vila nova da barquinha': 'Vila Nova da Barquinha',
}
DEPARTMENTS = {
    '22': 'Côtes-d’Armor', '29': 'Finistère', '35': 'Ille-et-Vilaine', '56': 'Morbihan',
    '44': 'Loire-Atlantique', '49': 'Maine-et-Loire', '53': 'Mayenne', '72': 'Sarthe', '85': 'Vendée',
}
DIATO_PT = re.compile(r'\b(?:concertinas?|acordeao diatonico|diatocello|les zeoles)\b')
OUT_OF_SCOPE = re.compile(
    r'\b(?:danses? de salon|line dance|soiree disco|bal country|biodanza|'
    r'romaria\w*|romeria\w*|cinema|exposition|conferencia)\b'
)


def read_html(url):
    return html.fromstring(fetch(url, as_json=False), parser=html.HTMLParser(encoding='UTF-8'))


def local_stamp(value, zone):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(zone)
    return value


def calendar_end(start, stop):
    """Treat dates as inclusive and keep a late-night session on its starting day."""
    first = start.date() if isinstance(start, datetime) else start
    if isinstance(stop, datetime):
        last = stop.date()
        if last == first + timedelta(days=1) and stop.time() < time(6):
            return first
        return last
    return stop or first


def dates_from_text(text, months):
    expression = (
        r'\b(\d{1,2})\s*(?:(' + '|'.join(months) + r')\s*)?'
        r'(?:-|–|—|&|au|et|a)\s*(\d{1,2})\s+(?:de\s+)?(' + '|'.join(months) + r')\s+(\d{4})\b'
    )
    match = re.search(expression, norm_dashes(text))
    if not match:
        return None
    begin, first_month, finish, second_month, year = match.groups()
    return (
        date(int(year), months.index(first_month or second_month) + 1, int(begin)),
        date(int(year), months.index(second_month) + 1, int(finish)),
    )


def norm_dashes(text):
    text = re.sub(r'\\[nrt]', ' ', str(text or ''))
    return ' '.join(norm(part) if part not in ('-', '–', '—', '&') else part
                    for part in re.split(r'([-–—&])', text)).strip()


def international_event(country, title, start, url, *, city, region, province, coords, **details):
    try:
        lat, lon = map(float, coords)
    except (ValueError, TypeError):
        return None
    if country == 'Francia':
        valid_point = 41 <= lat <= 52 and -6 <= lon <= 10
    else:
        valid_point = 30 <= lat <= 43 and -32 <= lon <= -6
    if not valid_point or not clean(city) or OUT_OF_SCOPE.search(norm(title)):
        return None
    row = event(uid(f'{country}:{url}:{start}'), title, start, url,
                location=(clean(city), clean(province), clean(region), lat, lon), **details)
    if row:
        row['country'] = country
    return row


def activity(text, fallback='Encuentro'):
    words = norm(text)
    for label, pattern in [
        ('Festival', r'\b(festival|fest i ball|festiball)\b'),
        ('Taller', r'\b(atelier\w*|stage\w*|oficina\w*|curso\w*|aula\w*)\b'),
        ('Baile', r'\b(bal\w*|fest noz|fest deiz|dancarem|dancas tradiciona\w*)\b'),
        ('Encuentro', r'\b(tertulia|encontro\w*|rencontre\w*|aniversario)\b'),
        ('Concierto', r'\b(concert\w*|concer trad|recital\w*)\b'),
    ]:
        if re.search(pattern, words):
            return [label]
    return types_for(text, fallback)


def has_diatonic(text):
    words = norm(text)
    return bool(DIAT.search(words) or DIATO_PT.search(words))


def openagenda_france():
    for offset in range(0, 1000, 100):
        query = urlencode({
            'where': f"originagenda_uid = '82566953' and location_countrycode = 'FR' "
                     f"and lastdate_end >= date'{TODAY - timedelta(days=1)}'",
            'limit': 100, 'offset': offset, 'order_by': 'firstdate_begin, uid',
        })
        page = fetch(f'{OPEN_DATA}?{query}')
        for row in page['results']:
            if json.loads(row.get('status') or '{"id":1}')['id'] != 1:
                continue
            title = row['title_fr']
            coords = row.get('location_coordinates') or {}
            text = ' '.join(str(row.get(field) or '') for field in
                            ('description_fr', 'longdescription_fr', 'keywords_fr'))
            links = json.loads(row.get('links') or '[]')
            original = next((item['link'] for item in links
                             if urlsplit(item.get('link', '')).hostname == 'agendatrad.org'), None)
            for session in json.loads(row.get('timings') or '[]'):
                start = local_stamp(session['begin'], PARIS)
                end = calendar_end(start, local_stamp(session.get('end') or session['begin'], PARIS))
                yield international_event(
                    'Francia', title, start.date(), original or row['canonicalurl'],
                    end=end, city=row['location_city'], region=row.get('location_region'),
                    province=row.get('location_department'), coords=(coords.get('lat'), coords.get('lon')),
                    venue=row.get('location_name'), types=activity(title+' '+str(row.get('keywords_fr') or '')),
                    diatonic=has_diatonic(title+' '+text), time_text=start.strftime('%H:%M'),
                )
        if offset + len(page['results']) >= page['total_count']:
            return
        if not page['results']:
            break
    raise ValueError('Paginación incompleta de OpenAgenda')


def tamm_kreiz():
    page = read_html(TAMM)
    candidates = {}
    for link in page.xpath('//a[starts-with(@href,"/evenement/")]'):
        if not re.fullmatch(r'/evenement/\d+/evenement', link.get('href')):
            continue
        caption = clean(link.text_content())
        span = re.search(r'\ble (\d{2})/(\d{2})/(\d{4})\b', caption)
        if not span:
            continue
        day, month, year = map(int, span.groups())
        start = date(year, month, day)
        if TODAY <= start <= HORIZON:
            candidates[link.get('href')] = start
    if not candidates and not page.xpath('//*[@id="blockagenda"]'):
        raise ValueError('Agenda de Tamm-Kreiz no reconocida')

    def read(item):
        path, start = item
        url = urljoin(TAMM, path)
        try:
            page = read_html(url)
        except Exception as error:
            if getattr(error, 'code', None) == 404:
                return None
            raise
        headline = clean(page.xpath('string(//h1)'))
        city = clean(page.xpath('string(//h1/a[starts-with(@href,"/ville/")])'))
        title = re.split(r'\s+le\s+(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\b',
                         headline, maxsplit=1, flags=re.I)[0]
        if re.search(r'\b(annule\w*|reporte\w*|supprime\w*)\b', norm(title)):
            return None
        raw_scripts = '\n'.join(page.xpath('//script/text()'))
        lat = re.search(r'\beve_geo_x\s*=\s*(-?[0-9.]+)', raw_scripts)
        lon = re.search(r'\beve_geo_y\s*=\s*(-?[0-9.]+)', raw_scripts)
        if not (lat and lon and title and city):
            return None
        details = page.xpath('//*[self::h3 or self::h4][normalize-space(.)="Lieu"]/following-sibling::p[1]')
        address = clean(details[0].text_content()) if details else ''
        venue = clean(details[0].xpath('string(.//strong[1])')) if details else ''
        postal = re.search(r'\b(\d{2})\d{3}\b', address)
        department = DEPARTMENTS.get(postal[1], '') if postal else ''
        region = 'Bretagne' if postal and postal[1] in {'22','29','35','56'} else ''
        if postal and postal[1] in {'44','49','53','72','85'}:
            region = 'Pays de la Loire'
        time_block = page.xpath('string(//h4[normalize-space(.)="Date et heure"]/following-sibling::p[1])')
        match = re.search(r'\b(\d{1,2})\s*h\s*(\d{2})?', time_block)
        hour = f'{int(match[1]):02}:{match[2] or "00"}' if match else ''
        details_text = ' '.join(page.xpath('//*[contains(@class,"blockcontent")]//p/text()'))
        return international_event(
            'Francia', title, start, url, city=city, region=region, province=department,
            coords=(lat[1], lon[1]), venue=venue, time_text=hour,
            types=activity(title), diatonic=has_diatonic(title+' '+details_text),
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        yield from pool.map(read, candidates.items())


def cnima():
    page = read_html(CNIMA)
    candidates = page.xpath('//h3[contains(.,"DIATONIQUE") or contains(.,"diatonique")]')
    if not candidates and not page.xpath('//h3'):
        raise ValueError('Agenda CNIMA no reconocida')
    for heading in candidates:
        block = heading.getparent()
        dates = ' '.join(clean(p.text_content()) for p in block.xpath('./p[position()<=3]'))
        span = dates_from_text(dates, MONTHS_FR)
        if not span:
            continue
        instructor = clean(heading.xpath('string(.//strong[1])'))
        title = clean(heading.xpath('string(./span[1])')) + (' '+instructor if instructor else '')
        anchor = re.search(r'\d+', block.get('id') or '')
        yield international_event(
            'Francia', title, span[0], CNIMA + ('#' + anchor[0] if anchor else ''),
            end=span[1], city="Saint-Sauves-d’Auvergne", province='Puy-de-Dôme',
            region='Auvergne-Rhône-Alpes', coords=(45.6104, 2.6968), venue='CNIMA',
            types=['Taller'], diatonic=True,
        )


def diato_trad():
    page = read_html(DIATO_TRAD)
    title = next((clean(heading.text_content()) for heading in page.xpath('//h1|//h2')
                  if 'fete de l accordeon diatonique' in norm(heading.text_content())), '')
    text = ' '.join(page.xpath('//main//text()') or page.xpath('//body//text()'))
    match = re.search(r'(?:les\s+)?\d{1,2}\s*(?:&|et|–|-)\s*\d{1,2}\s+\w+\s+20\d{2}', clean(text))
    span = dates_from_text(match[0], MONTHS_FR) if match else None
    if not title or not span or 'nanterre' not in norm(text):
        raise ValueError('Programa de Diato Trad no reconocido')
    yield international_event(
        'Francia', title, span[0], DIATO_TRAD, end=span[1],
        city='Nanterre', province='Hauts-de-Seine', region='Île-de-France',
        coords=(48.894, 2.206), types=['Festival'], diatonic=True,
    )


@lru_cache(maxsize=128)
def portugal_place(name):
    municipality = PORTUGAL_ALIASES.get(norm(name), name)
    try:
        data = fetch('https://json.geoapi.pt/municipio/' + quote(municipality, safe=''))
    except Exception as error:
        if getattr(error, 'code', None) in (400, 404, 422):
            return None
        raise
    feature = data.get('geojson') or {}
    centers = (feature.get('properties') or {}).get('centros') or {}
    point = centers.get('centro')
    district = data.get('distrito') or data.get('distrito_ilha')
    if not point or not district or norm(data.get('nome')) != norm(municipality):
        return None
    return clean(district), point[::-1]


def city_from_calendar(title, venue):
    if '|' in title:
        name, place = map(clean, title.rsplit('|', 1))
        if place and len(place) < 70:
            return name, place
    normalized = norm(venue)
    for key, place in PORTUGAL_VENUES.items():
        if normalized.startswith(key):
            return clean(title), place
    for part in reversed(re.split(r'[,·|]', venue)):
        place = clean(part)
        if re.fullmatch(r"[\wÀ-ÿ' -]{3,48}", place) and place:
            return clean(title), place
    return clean(title), ''


def folk_lisboa():
    calendar = Calendar.from_ical(fetch(PORTUGAL_ICAL, as_json=False))
    for item in calendar.walk('VEVENT'):
        raw_start = item.get('DTSTART')
        if not raw_start or str(item.get('STATUS', '')).upper() in {'CANCELLED', 'TENTATIVE'}:
            continue
        start = local_stamp(raw_start.dt, LISBON)
        finish = item.get('DTEND')
        if finish:
            end = local_stamp(finish.dt, LISBON)
            if not isinstance(end, datetime):
                end -= timedelta(days=1)  # iCalendar DATE end is exclusive.
        else:
            end = start
        start_date = start.date() if isinstance(start, datetime) else start
        end_date = calendar_end(start, end)
        if end_date < TODAY or start_date > HORIZON:
            continue
        venue = clean(item.get('LOCATION'))
        title, city = city_from_calendar(str(item.get('SUMMARY', '')), venue)
        description = str(item.get('DESCRIPTION', ''))
        link = re.search(r'^\s*Evento:\s*([^\s]+)', description, flags=re.I | re.M)
        url = str(item.get('URL', '') or (link[1] if link else '')).strip()
        if url.startswith('/events/'):
            url = urljoin('https://www.facebook.com', url)
        if not city or not url_ok(url):
            continue
        place = portugal_place(city)
        if not place:
            continue
        district, coords = place
        yield international_event(
            'Portugal', title, start_date, url, end=end_date, city=city, region=district, province=district,
            coords=coords, venue=venue, time_text=start.strftime('%H:%M') if isinstance(start, datetime) else '',
            types=activity(title, 'Baile'), diatonic=has_diatonic(title+' '+description),
        )


def tradballs():
    page = read_html(TRADBALLS)
    listings = page.xpath('//li[a[starts-with(@href,"/e/")] and time[@datetime]]')
    if not listings and not page.xpath('//h1[contains(.,"Tradballs")]'):
        raise ValueError('Calendario Tradballs no reconocido')
    for listing in listings:
        start = local_stamp(listing.xpath('string(time/@datetime)'), LISBON)
        if not TODAY <= start.date() <= HORIZON:
            continue
        url = urljoin(TRADBALLS, listing.xpath('string(a/@href)'))
        details = read_html(url)
        for raw in details.xpath('//script[@type="application/ld+json"]/text()'):
            payload = json.loads(raw)
            for item in payload if isinstance(payload, list) else [payload]:
                if item.get('@type') != 'Event' or not str(item.get('eventStatus', '')).endswith('EventScheduled'):
                    continue
                location = item.get('location') or {}
                address = location.get('address') or {}
                if address.get('addressCountry') != 'PT':
                    continue
                city = clean(address.get('addressLocality'))
                city = PORTUGAL_ALIASES.get(norm(city), city)
                title, _ = city_from_calendar(item['name'], '')
                place = portugal_place(city) if city else None
                if not place:
                    continue
                district, _ = place
                geo = location.get('geo') or {}
                start = local_stamp(item['startDate'], LISBON)
                end = calendar_end(start, local_stamp(item.get('endDate') or item['startDate'], LISBON))
                yield international_event(
                    'Portugal', title, start.date(), item.get('url') or url,
                    end=end, city=city, region=district, province=district,
                    coords=(geo.get('latitude'), geo.get('longitude')), venue=location.get('name'),
                    time_text=start.strftime('%H:%M'), types=activity(title),
                    diatonic=has_diatonic(title+' '+str(item.get('description') or '')),
                )


def fmm_sines():
    page = read_html(FMM)
    for link in page.xpath('//a[contains(@href,"news_id=")]'):
        headline = clean(link.text_content())
        edition = re.search(r'\bfmm sines (20\d{2})\b', norm(headline))
        if not edition:
            continue
        # The official announcement places the edition year before the dates.
        span = dates_from_text(headline + ' ' + edition[1], MONTHS_PT)
        if not span:
            continue
        yield international_event(
            'Portugal', f'FMM Sines – Festival Músicas do Mundo {edition[1]}',
            span[0], urljoin(FMM, link.get('href')), end=span[1],
            city='Sines', region='Setúbal', province='Setúbal', coords=(37.956, -8.869),
            types=['Festival'],
        )


PYRENEES_CALENDAR = 'https://agendatrad.org/calendar/France/'
PYRENEES_DEPARTMENTS = {
    '09': ('Occitanie', 'Ariège', 'Ariege'),
    '64': ('Nouvelle-Aquitaine', 'Pyrénées-Atlantiques', 'Pyrenees-Atlantiques'),
    '65': ('Occitanie', 'Hautes-Pyrénées', 'Hautes-Pyrenees'),
    '66': ('Occitanie', 'Pyrénées-Orientales', 'Pyrenees-Orientales'),
}


def agendatrad_pyrenees():
    """Consult the local agendas and locate each event using the French commune directory."""
    def read_department(item):
        code, (region, department, slug) = item
        calendar = PYRENEES_CALENDAR + region + '/' + slug
        communes = fetch(
            f'https://geo.api.gouv.fr/departements/{code}/communes?fields=nom,centre'
        )
        towns = {norm(row['nom']): (row['nom'], row['centre']['coordinates'][::-1])
                 for row in communes if row.get('centre')}
        results = []
        pending = [calendar]
        visited = set()
        while pending:
            url = pending.pop()
            if url in visited:
                continue
            if len(visited) >= 16:
                raise ValueError(f'Paginación incompleta de AgendaTrad ({department})')
            visited.add(url)
            page = read_html(url)
            if 'calendrier de musique et danse folk' not in norm(page.xpath('string(//h1)')):
                raise ValueError(f'Calendario de AgendaTrad no reconocido ({department})')
            for path in page.xpath('//a[contains(@href,"?page=")]/@href'):
                candidate = urljoin(calendar, path)
                if re.fullmatch(re.escape(calendar) + r'\?page=[1-9]\d*', candidate) and candidate not in visited:
                    pending.append(candidate)
            for card in page.xpath('//div[@class="event"]'):
                title = clean(card.xpath('string(.//h4/a)'))
                local = card.xpath('.//p[@class="event_city"]')
                if not local or re.search(r'\b(annule\w*|reporte\w*|supprime\w*)\b', norm(title)):
                    continue
                city = clean(local[0].xpath('string(text()[1])'))
                # AgendaTrad's cross-border posts use Le Perthus as the map placeholder for these Catalan events.
                if norm(city) == 'le perthus' and re.search(r'\b(undarius|bal du llemena)\b', norm(title)):
                    continue
                place = towns.get(norm(city))
                times = local[0].xpath('.//time/@datetime')
                path = card.xpath('string(.//h4/a/@href)')
                if not place or not times or not re.fullmatch(r'/e_20\d{2}-\d{2}/[^/?#]+', path):
                    continue
                start = local_stamp(times[0], PARIS)
                end = calendar_end(start, local_stamp(times[-1], PARIS))
                if end < TODAY or start.date() > HORIZON:
                    continue
                city, coordinates = place
                labels = ' '.join(card.xpath('.//span[contains(@class,"badge-event_types")]/text()'))
                text = ' '.join((title, labels))
                results.append(international_event(
                    'Francia', title, start.date(), urljoin(calendar, path), end=end,
                    city=city, region=region, province=department, coords=coordinates,
                    time_text=start.strftime('%H:%M'), types=activity(text), diatonic=has_diatonic(text),
                ))
        return results

    with ThreadPoolExecutor(max_workers=4) as pool:
        for records in pool.map(read_department, PYRENEES_DEPARTMENTS.items()):
            yield from records


INTERNATIONAL_SOURCES = {
    'fr-at': ('AgendaTrad · OpenAgenda', OPEN_AGENDA, 'Agenda francesa de música y bailes de raíz.', openagenda_france),
    'fr-pyr': ('AgendaTrad · Pirineos franceses', PYRENEES_CALENDAR + 'Occitanie/Hautes-Pyrenees', 'Ariège, Hautes-Pyrénées, Pyrénées-Atlantiques y Pyrénées-Orientales.', agendatrad_pyrenees),
    'fr-tk': ('Tamm-Kreiz', TAMM, 'Bailes, conciertos y talleres de tradición bretona.', tamm_kreiz),
    'fr-cn': ('CNIMA', CNIMA, 'Cursos de acordeón diatónico en Francia.', cnima),
    'fr-dt': ('Diato Trad', DIATO_TRAD, 'Programa de la fiesta de acordeón diatónico de Nanterre.', diato_trad),
    'pt-tb': ('Tradballs', TRADBALLS, 'Agenda de la cooperativa portuguesa de música y danza tradicional.', tradballs),
    'pt-fl': ('Folk Lisboa · calendario de Portugal', FOLK_LISBOA, 'Calendario público portugués de baile y música folk.', folk_lisboa),
    'pt-fmm': ('FMM Sines', FMM, 'Anuncios del Festival Músicas do Mundo de Sines.', fmm_sines),
}

