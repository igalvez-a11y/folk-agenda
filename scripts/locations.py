"""Resolve a venue or municipality to the locality and province shown in the agenda."""
from collections import defaultdict
import json
from pathlib import Path
import re
import unicodedata


def key(value):
    """Match spelling variants without using approximate lookups."""
    decomposed = unicodedata.normalize("NFKD", str(value or "")).casefold()
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", plain))


catalogue = json.loads(Path(__file__).with_name("municipalities.json").read_text(encoding="utf-8"))
municipalities = defaultdict(set)
for province, entry in catalogue["provinces"].items():
    region, names = entry
    for name in names:
        for spelling in [name, *name.split("/")]:
            municipalities[key(spelling)].add((spelling, province, region))

# FeMuDaTraCa often supplies a venue label instead of a municipality.
# Cartellà is a locality in the municipality of Sant Gregori.
VENUE_LOCALITIES = {
    "Casinet d'Hostafrancs": "Barcelona",
    "Casal Cívic i Comunitari Barcelona-Gràcia": "Barcelona",
    "Plaça de Santa Llúcia de Taradell": "Taradell",
    "a la Plaça del Rei": "Barcelona",
    "Casal Popular El Tallaret": "Sabadell",
    "Casa Caritat de Manresa": "Manresa",
    "Centre cívic de la Guixa, Vic": "Vic",
    "Centre Cultural Albareda, de Barcelona": "Barcelona",
    "Espai Cívic La Rosaleda": "Girona",
    "Parc de Sant Jordi - TERRASSA": "Terrassa",
    "Centre Cívic Sant Narcís": "Girona",
    "Ateneu Santcugatenc": "Sant Cugat del Vallès",
    "La Palma - Reus": "Reus",
    "Casa de Menorca de Barcelona": "Barcelona",
    "Casal Cívic MANRESA-MION PUIGBERENGUER": "Manresa",
    "Local Acondicionament - Sala Gran": "Terrassa",
    "La troca Granollers": "Granollers",
    "Centre Cívic Barri Vell Girona": "Girona",
    "Rambla cantonada C/ Abeuradors": "Girona",
    "Espai Cívic Centre": "Igualada",
    "ESCOLA PUIGGRACIOS": "La Garriga",
    "plaça de la font, Prats i Sansor": "Prats i Sansor",
    "Plaça de la Vila (Santa Coloma de Gramenet)": "Santa Coloma de Gramenet",
    "Plaça de l'estudiant - Vic": "Vic",
    "Espai Cultural Mercat dels Barris de Muntanya (El Mercat)": "Barcelona",
    "TERRASSA - Casal Cívic de Sant Pere": "Terrassa",
    "Factoria Cultural Coma Cros, Salt": "Salt",
}
VENUE_LOCALITIES = {key(venue): municipality for venue, municipality in VENUE_LOCALITIES.items()}
CATALONIA_FEED = "https://calendari.femudatraca.cat/"


REGION_ALIASES = {
    "comunitat valenciana": "comunidad valenciana",
    "comunidad de madrid": "madrid",
    "comunidad foral de navarra": "navarra",
    "principado de asturias": "asturias",
    "region de murcia": "murcia",
    "islas baleares": "illes balears",
}


def region_key(value):
    name = key(value)
    return REGION_ALIASES.get(name, name)


def find_municipality(value, region):
    matches = municipalities.get(key(value), ())
    provinces = {province for _, province, _ in matches}
    if len(provinces) > 1:
        candidate_region = region_key(region)
        matches = [
            match for match in matches
            if region_key(match[2]) == candidate_region
        ]
        provinces = {province for _, province, _ in matches}
    if len(provinces) == 1:
        province = next(iter(provinces))
        # Prefer an exact name, then the shortest matching bilingual spelling.
        locality = min(
            (name for name, _, _ in matches),
            key=lambda name: (name.casefold() != str(value).strip().casefold(), len(name), name),
        )
        return {"locality": locality, "province": province}
    return {}


def event_location(event, address=None):
    """Use a checked venue alias, an exact municipality, or a structured address."""
    locality = event.get("city") or ""
    region = event.get("region")
    if str(event.get("url", "")).startswith(CATALONIA_FEED):
        venue = key(locality)
        if venue == "cartella":
            return {"locality": "Cartellà", "province": "Girona"}
        if venue == "centre societaire cents":
            return {"locality": "Luxemburgo", "country": "Luxemburgo"}
        if venue in VENUE_LOCALITIES:
            return find_municipality(VENUE_LOCALITIES[venue], region)
    match = find_municipality(locality, region)
    if match:
        return match
    if isinstance(address, str):
        address_parts = re.split(r"[,;\n]", address)
        # Exact components of addresses with a Spanish postcode or regional hint.
        candidates = [
            find_municipality(re.sub(r"^\d{5}\s+", "", part.strip()), region)
            for part in address_parts
            if part.strip() and region_key(part) != region_key(region)
        ]
        candidates = {(item["locality"], item["province"]) for item in candidates if item}
        if len(candidates) == 1:
            town, province = candidates.pop()
            return {"locality": town, "province": province}
    return {}
