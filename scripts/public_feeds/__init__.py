"""Read and merge public event feeds while keeping verified editor entries."""
from concurrent.futures import ThreadPoolExecutor
import re
from urllib.parse import urlsplit

from .common import norm
from .sources import SOURCES
from .international import INTERNATIONAL_SOURCES

SOURCES = {**SOURCES, **INTERNATIONAL_SOURCES}

REGION_NAMES = {
    'Comunitat Valenciana': 'Comunidad Valenciana', 'Comunidad de Madrid': 'Madrid',
    'Comunidad Foral de Navarra': 'Navarra', 'Principado de Asturias': 'Asturias',
    'Región de Murcia': 'Murcia',
}


def agenda_record(code, entry):
    record = {
        'date': entry['start'], 'title': entry['title'], 'city': entry['city'],
        'locality': entry['city'], 'province': entry['province'],
        'region': REGION_NAMES.get(entry['region'], entry['region']),
        'lat': entry['lat'], 'lon': entry['lon'], 'type': entry['types'][0],
        'diatonic': entry['diatonic'], 'url': entry['url'],
        'feed': code, 'source': SOURCES[code][0],
    }
    if entry.get('country'):
        record['country'] = entry['country']
    if entry['end'] != entry['start']:
        record['end_date'] = entry['end']
    if entry['venue']:
        record['venue'] = entry['venue']
    hour = re.match(r'^([0-9]{1,2}):([0-5][0-9])(?:\b|\s)', entry['time'])
    if hour and int(hour[1]) < 24:
        record['time'] = f'{int(hour[1]):02d}:{hour[2]}'
    return record


def collect_one(code):
    label, _, _, read = SOURCES[code]
    try:
        # Keep the previous snapshot on a failed or incomplete fetch.
        batch = [agenda_record(code, row) for row in read() if row is not None]
        print(f'{label}: {len(batch)} citas disponibles', flush=True)
        return code, batch
    except Exception as error:
        print(f'{label}: no se pudo actualizar ({type(error).__name__}: {error})', flush=True)
        return code, None


def collect():
    with ThreadPoolExecutor(max_workers=8) as pool:
        return {code: batch for code, batch in pool.map(collect_one, SOURCES) if batch is not None}


def merge_events(previous, batches):
    """Refresh only sources that responded, without replacing curated records."""
    existing = [event for event in previous if event.get('feed') not in batches]
    feeds = batches.items()

    def location(event):
        return norm(event.get('locality') or event['city'])

    def title_key(event):
        title = event['title']
        suffix = re.search(r'\s*\(([^()]*)\)\s*$', title)
        if suffix and norm(suffix[1]) == location(event):
            title = title[:suffix.start()]
        title = norm(title)
        if title.startswith('folkestoltes'):
            title = 'folkestoltes'
        if event.get('country') == 'Portugal' and title.startswith('tertulia trad'):
            title = 'tertulia trad'
        return event['date'], event.get('country') or 'España', location(event), title

    def link_key(event):
        url = urlsplit(event['url'])
        return event['date'], event.get('country') or 'España', location(event), (url.hostname or '').removeprefix('www.'), url.path.rstrip('/'), url.query

    titles = {title_key(event): event for event in existing}
    links = {link_key(event): event for event in existing}
    counts = {}
    for code, batch in feeds:
        counts[code] = 0
        for event in batch:
            existing_event = titles.get(title_key(event)) or links.get(link_key(event))
            if existing_event:
                # A curated entry can gain a precise schedule or an end date from a matching source.
                for field in ('time', 'venue', 'end_date'):
                    if event.get(field) and not existing_event.get(field):
                        existing_event[field] = event[field]
                if event['diatonic']:
                    existing_event['diatonic'] = True
                continue
            existing.append(event)
            titles[title_key(event)] = event
            links[link_key(event)] = event
            counts[code] += 1
    return existing, counts
