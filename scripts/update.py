import json, re, datetime, urllib.request, html
from pathlib import Path
p=Path("events.json")
data=json.loads(p.read_text())
sources=[("https://calendari.femudatraca.cat/","Cataluña"),("https://folquemadrid.es/","Madrid"),("https://trikitixa.eus/","País Vasco")]
today=datetime.date.today().isoformat()
events={(e["date"],e["title"].casefold()):e for e in data["events"] if e["date"]>=today}
def walk(x):
    if isinstance(x,list):
        for y in x: yield from walk(y)
    elif isinstance(x,dict):
        if any(str(t).endswith("Event") for t in ([x.get("@type")] if isinstance(x.get("@type"),str) else x.get("@type",[]))): yield x
        for y in x.values():
            if isinstance(y,(dict,list)): yield from walk(y)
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
if not success: raise SystemExit("No se pudo consultar ninguna fuente")
p.write_text(json.dumps({"updated":today,"events":sorted(events.values(),key=lambda e:e["date"])},ensure_ascii=False,indent=2)+"\n")
