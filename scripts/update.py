import json, re, datetime, urllib.request, html
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo
from locations import event_location, key
from public_feeds import collect as collect_public_feeds, merge_events
p=Path("events.json")
data=json.loads(p.read_text())
sources=[("https://calendari.femudatraca.cat/","Cataluña"),("https://folquemadrid.es/","Madrid"),("https://trikitixa.eus/","País Vasco")]
sources += [["https://www.diariofolk.com/festival/","España"],["https://21boutons.wordpress.com/agenda/","Cataluña"],["https://baladans.com/","Cantabria"],["https://folkirrika.eus/index.php/es/","País Vasco"],["https://bufanuvols.net/agenda","Cataluña"],["https://getxo-kultura.eus/","País Vasco"]]
sources += [["https://conciertos.club/conciertos/estilos/folk","España"],["https://luarnalubre.com/es/","España"],["https://kehay.es/artista/korrontzi","País Vasco"],["https://www.fetenfeten.net/eventos/categor%C3%ADa/proximos-conciertos-de-feten-feten/lista/","España"],["https://stagefans.es/estilos/folk/","España"],["https://agendaconcerts.cat/style/33/folk","España"]]
today=datetime.date.today().isoformat()
upcoming = [event for event in data["events"] if (event.get("end_date") or event["date"]) >= today]
approved = [event for event in upcoming if "submission" in event]
international = [
    event for event in upcoming
    if "submission" not in event and event.get("country") in {"Francia", "Portugal"}
]
events = {
    (event["date"], event["title"].casefold()): event for event in upcoming
    if "submission" not in event and event.get("country") not in {"Francia", "Portugal"}
}
def walk(x):
    if isinstance(x,list):
        for y in x: yield from walk(y)
    elif isinstance(x,dict):
        if any(str(t).endswith("Event") for t in ([x.get("@type")] if isinstance(x.get("@type"),str) else x.get("@type",[]))): yield x
        for y in x.values():
            if isinstance(y,(dict,list)): yield from walk(y)
feed_pool = ThreadPoolExecutor(max_workers=1)
feed_task = feed_pool.submit(collect_public_feeds)
success=0
for url,region in sources:
    try:
        req=urllib.request.Request(url,headers={"User-Agent":"FolkAgenda/1.0"})
        page=urllib.request.urlopen(req,timeout=30).read().decode("utf-8","replace")
        success+=1
        for raw in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',page,re.S|re.I):
            try: nodes=list(walk(json.loads(raw)))
            except ValueError: continue
            for n in nodes:
                date=str(n.get("startDate",""))[:10]; title=n.get("name",""); link=n.get("url","")
                loc=n.get("location",{}); loc=loc if isinstance(loc,dict) else {}
                addr=loc.get("address",{}); addr=addr if isinstance(addr,dict) else {}
                city=addr.get("addressLocality",""); geo=loc.get("geo",{}); geo=geo if isinstance(geo,dict) else {}
                if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}",date) and date>=today and isinstance(title,str) and title and city and isinstance(link,str) and link.startswith("https://")): continue
                if "EventCancelled" in str(n.get("eventStatus","")): events.pop((date,title.casefold()),None); continue
                desc=(title+" "+str(n.get("description",""))).casefold()
                typ=next((v for k,v in [("taller","Taller"),("festival","Festival"),("ball","Baile"),("baile","Baile"),("encuentro","Encuentro"),("concert","Concierto")] if k in desc),"Encuentro")
                e=dict(date=date,title=title,city=city,region=region,type=typ,diatonic=any(k in desc for k in ["diatón","diatòn","trikitix","diatonic"]),url=link)
                try: e.update(lat=float(geo["latitude"]),lon=float(geo["longitude"]))
                except (KeyError,ValueError,TypeError): pass
                events[(date,title.casefold())]=e
    except Exception as exc: print(url,exc)

def gancio_date(value):
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 100000000000 else value
        return datetime.datetime.fromtimestamp(seconds, ZoneInfo("Europe/Madrid")).date().isoformat()
    raw_date = str(value)[:10]
    return raw_date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date) else ""


# Gancio public API: native calendar entries, not only JSON-LD.
try:
    req=urllib.request.Request("https://calendari.femudatraca.cat/api/events",headers={"User-Agent":"FolkAgenda/1.0","Accept":"application/json"})
    raw=json.load(urllib.request.urlopen(req,timeout=45))
    rows=raw if isinstance(raw,list) else raw.get("events",raw.get("data",[]))
    for n in rows:
        try:
            date = gancio_date(n.get("start_datetime", n.get("start")))
            end_date = gancio_date(n.get("end_datetime", n.get("end")))
            # La fitxa del taller del 25/12 indica 18–19 h del mateix dia.
            if n.get("slug") == "taller-de-dansa-catalana-13" and date == "2026-12-25":
                end_date = date
            if not date or (end_date or date) < today:
                continue
            title=n.get("title",""); slug=n.get("slug"); place=n.get("place") or {}
            if not title or not slug or not isinstance(place,dict): continue
            city=place.get("city") or place.get("name") or place.get("address") or ""
            if not city: continue
            desc=(title+" "+str(n.get("description",""))+" "+str(n.get("tags",[]))).casefold()
            typ=next((v for k,v in [("taller","Taller"),("curs","Taller"),("festival","Festival"),("fira","Feria"),("concert","Concierto"),("ball","Baile"),("trobada","Encuentro")] if k in desc),"Encuentro")
            e=dict(date=date,title=title,city=city,region="Cataluña",type=typ,diatonic=any(k in desc for k in ["diatón","diatòn","trikitix","diatonic"]),url="https://calendari.femudatraca.cat/event/"+str(slug))
            if end_date > date:
                e["end_date"] = end_date
            e.update(event_location(e, place.get("address")))
            try: e.update(lat=float(place.get("latitude",place.get("lat"))),lon=float(place.get("longitude",place.get("lon",place.get("lng")))))
            except (TypeError,ValueError): pass
            events[(date,title.casefold())]=e
        except Exception as exc: print("Gancio entry",exc)
    success+=1
    print("Gancio entries:",len(rows))
except Exception as exc: print("Gancio API",exc)

public_batches = feed_task.result()
feed_pool.shutdown()
if not success and not public_batches: raise SystemExit("No se pudo consultar ninguna fuente")
for event in events.values():
    event.update(event_location(event))
def event_key(event):
    return event["date"], key(event["title"]), key(event.get("locality") or event.get("city"))

approved_keys = {event_key(event) for event in approved}
combined = approved + [event for event in events.values() if event_key(event) not in approved_keys]
combined.extend(international)
combined, new_by_feed = merge_events(combined, public_batches)
# Treureball avisa que no hi ha sessió el 30 de desembre.
combined = [
    event for event in combined
    if (event["date"], event["url"]) != ("2026-12-30", "https://calendari.femudatraca.cat/event/treureball-terrassa-taller-de-danses-del-mon-104")
]
# No es una actividad: el organizador informa de que no habrá Treureball.
# Evitar que las importaciones vuelvan a publicar estos avisos como talleres.
combined = [
    event for event in combined
    if not re.match(r"^\s*avui\s+no\s+hi\s+ha\s+treureball\b", event.get("title", ""), re.I)
]

# Tamm-Kreiz publicó dos fichas del mismo concierto: mismo artista,
# organizador, fecha, hora y recinto. Conservar la ficha más completa.
# No eliminar la segunda si la primera no está disponible.
canonical = ("2026-12-30", "https://tamm-kreiz.bzh/evenement/78282/evenement")
duplicate = ("2026-12-30", "https://tamm-kreiz.bzh/evenement/78298/evenement")
if any((event["date"], event["url"]) == canonical for event in combined):
    combined = [event for event in combined if (event["date"], event["url"]) != duplicate]
print("Nuevas citas por fuente:", json.dumps(new_by_feed, ensure_ascii=False))
p.write_text(json.dumps({"updated": today, "events": sorted(combined, key=lambda e: (e["date"], e.get("time", "")))}, ensure_ascii=False, indent=2) + "\n")
