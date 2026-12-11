"""Publish the proposal snapshot captured when a maintainer approves an issue."""
import datetime
import gzip
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from locations import key


APPROVAL_LABEL = "evento-aprobado"
FORM_TAG = "<!-- folk-agenda-event:v1 -->"
EVENT_TYPES = {"Concierto", "Taller", "Festival", "Feria", "Encuentro", "Baile", "Otro"}
REGION_LABELS = {
    "Comunitat Valenciana": "Comunidad Valenciana",
    "Comunidad de Madrid": "Madrid",
    "Comunidad Foral de Navarra": "Navarra",
    "Principado de Asturias": "Asturias",
    "Región de Murcia": "Murcia",
}


def field(data, name, maximum, required=True):
    value = data.get(name, "")
    if not isinstance(value, str) or len(value) > maximum or any(ord(char) < 32 for char in value):
        raise ValueError(f"Campo no válido: {name}")
    value = value.strip()
    if required and not value:
        raise ValueError(f"Falta el campo: {name}")
    return value


def municipality(city, province, catalogue):
    def names(value):
        return {key(value), *(key(spelling) for spelling in value.split("/"))}

    matches = [
        (name, region, latitude, longitude)
        for name, code, latitude, longitude in catalogue["cities"]
        for province_name, region in [catalogue["provinces"][code]]
        if province_name == province and key(city) in names(name)
    ]
    if len(matches) != 1:
        raise ValueError("No se encontró una localidad inequívoca en la provincia indicada.")
    name, region, latitude, longitude = matches[0]
    locality = city if key(city) in names(name) else name
    return locality, REGION_LABELS.get(region, region), latitude, longitude


def proposal_event(payload, catalogue, today):
    if payload.get("action") != "labeled" or payload.get("label", {}).get("name") != APPROVAL_LABEL:
        raise ValueError("Esta ejecución requiere la etiqueta de aprobación.")
    issue = payload["issue"]
    body = issue.get("body") or ""
    if len(body) > 16000:
        raise ValueError("La propuesta es demasiado larga.")
    match = re.search(re.escape(FORM_TAG) + r"\s*\n```json\n(.*?)\n```\s*$", body, re.DOTALL)
    if not match:
        raise ValueError("La propuesta debe crearse con el formulario de la agenda.")
    data = json.loads(match[1])
    if not isinstance(data, dict):
        raise ValueError("Ficha de propuesta no válida.")
    title = field(data, "title", 140)
    start = datetime.date.fromisoformat(field(data, "date", 10))
    if start < today:
        raise ValueError("La fecha del evento ya ha pasado.")
    time = field(data, "time", 5, required=False)
    if time and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", time):
        raise ValueError("La hora no es válida.")
    event_type = field(data, "type", 20)
    if event_type not in EVENT_TYPES or type(data.get("diatonic")) is not bool:
        raise ValueError("Tipo de actividad o indicación de diatónico no válida.")
    url = field(data, "url", 600)
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or "." not in parsed.hostname or parsed.username or parsed.password or any(char.isspace() for char in url):
        raise ValueError("El enlace de referencia debe ser una URL pública HTTPS.")
    city = field(data, "city", 100)
    province = field(data, "province", 45)
    venue = field(data, "venue", 140)
    locality, region, lat, lon = municipality(city, province, catalogue)
    event = {
        "date": start.isoformat(), "title": title, "city": locality, "locality": locality,
        "province": province, "region": region, "type": event_type, "diatonic": data["diatonic"],
        "url": url, "venue": venue, "lat": lat, "lon": lon, "submission": int(issue["number"]),
    }
    if time:
        event["time"] = time
    return event


def merge_event(data, event):
    """Replace a previously approved version; reject duplicates from other sources."""
    events = [item for item in data["events"] if item.get("submission") != event["submission"]]
    if any(item["date"] == event["date"] and key(item["title"]) == key(event["title"])
           and key(item.get("locality") or item.get("city")) == key(event["locality"]) for item in events):
        raise ValueError("Ya existe un evento con ese título, fecha y localidad.")
    events.append(event)
    return sorted(events, key=lambda item: (item["date"], item.get("time", ""), item["title"].casefold()))


def main():
    today = datetime.datetime.now(ZoneInfo("Europe/Madrid")).date()
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if payload.get("label", {}).get("name") != APPROVAL_LABEL:
        raise ValueError("Esta ejecución requiere la etiqueta de aprobación.")
    path = Path("events.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    if payload["action"] == "unlabeled":
        proposal_number = int(payload["issue"]["number"])
        data["events"] = [event for event in data["events"] if event.get("submission") != proposal_number]
    else:
        with gzip.open(Path(__file__).with_name("municipal_centres.json.gz"), "rt", encoding="utf-8") as file:
            catalogue = json.load(file)
        data["events"] = merge_event(data, proposal_event(payload, catalogue, today))
    data["updated"] = today.isoformat()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"No se publicó la propuesta: {error}") from None
