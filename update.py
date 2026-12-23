"""Haalt Kamerbrieven op, zoekt in de volledige tekst en maakt site/index.html."""
import datetime as dt, html, io, json, os, re, time
import requests
from pypdf import PdfReader
from docx import Document

# Pas dit gerust aan
TERMEN = ["Zaandam", "Zaanstad", "Purmerend", "Edam-Volendam", "Oostzaan", "Landsmeer", "Wormerland", "Waterland"]
START = dt.date(2026, 12, 16)  # oudere brieven worden overgeslagen
OVERLAP_DAGEN = 21       # later publicaties alsnog meenemen

API = "https://gegevensmagazijn.tweedekamer.nl/OData/v4/2.0"
PATROON = re.compile(r"\b(" + "|".join(map(re.escape, TERMEN)) + r")", re.I)

def get(url, **kw):
    for poging in range(3):
        try:
            r = requests.get(url, timeout=60, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if poging == 2:
                raise
            time.sleep(5)

def brieven(sinds):
    url = f"{API}/Document"
    params = {"$filter": f"Verwijderd eq false and Soort eq 'Brief regering' and Datum ge {sinds}T00:00:00Z",
              "$orderby": "Datum desc"}
    while url:
        data = get(url, params=params).json()
        yield from data["value"]
        url, params = data.get("@odata.nextLink"), None

def tekst(doc):
    inhoud = get(f"{API}/Document/{doc['Id']}/resource").content
    if inhoud[:4] == b"%PDF":
        return " ".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(inhoud)).pages)
    d = Document(io.BytesIO(inhoud))
    cellen = [c.text for t in d.tables for r in t.rows for c in r.cells]
    return " ".join([p.text for p in d.paragraphs] + cellen)

def fragmenten(t):
    t = " ".join(t.split())
    uit, einde = [], 0
    for m in PATROON.finditer(t):
        if m.start() >= einde and len(uit) < 3:
            einde = m.end() + 180
            uit.append(t[max(0, m.start() - 180):einde])
    return uit

def pagina(data):
    e = html.escape
    items = ""
    for b in sorted(data["brieven"].values(), key=lambda b: b["datum"], reverse=True):
        citaten = "".join("<p>…" + PATROON.sub(r"<mark>\1</mark>", e(f)) + "…</p>" for f in b["fragmenten"])
        nr = e(b["nummer"])
        items += (f'<article data-id="{nr}"><time>{dt.date.fromisoformat(b["datum"]):%d-%m-%Y}</time>'
                  f'<h2><a href="https://www.tweedekamer.nl/kamerstukken/brieven_regering/detail?id={nr}&amp;did={nr}">'
                  f'{e(b["titel"])}</a></h2>{citaten}</article>')
    fout = f'<p>Let op: {data["mislukt"]} brieven konden niet worden gelezen.</p>' if data["mislukt"] else ""
    return f'''<!doctype html><html lang="nl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kamerpost Zaanstad en Purmerend</title>
<style>
:root{{--bg:#f3f7f6;--ink:#12302b;--groen:#1f6b52;--mark:#ffe27a;color-scheme:light dark}}
@media(prefers-color-scheme:dark){{:root{{--bg:#10201d;--ink:#e4eeeb;--groen:#7fd1b0;--mark:#6b5600}}}}
body{{background:var(--bg);color:var(--ink);font:17px/1.6 Georgia,serif;max-width:42rem;margin:auto;padding:1.5rem}}
h1{{font-size:2.2rem;line-height:1.15;border-bottom:6px double var(--groen);padding-bottom:.6rem}}
h2{{font-size:1.2rem;line-height:1.35;margin:.2rem 0}}a{{color:var(--groen)}}
article{{border-bottom:1px solid var(--groen);padding:1rem 0}}mark{{background:var(--mark);color:inherit}}
.nieuw{{border-left:6px solid var(--groen);padding-left:.8rem}}.nieuw time::after{{content:" nieuw";font-weight:bold}}
button{{font:inherit;padding:.4rem .8rem}}
</style><h1>Kamerpost over Zaanstad en Purmerend</h1>
<p>Bijgewerkt op {data["bijgewerkt"]}. Gezocht op: {e(", ".join(TERMEN))}.</p>{fout}
<p id="aantal"></p><button id="gelezen">Markeer alles als gelezen</button>
{items or "<p>Nog geen brieven gevonden.</p>"}<script>
const sleutel="kamerpost-gezien",knop=document.getElementById("gelezen"),regel=document.getElementById("aantal");
const lijst=[...document.querySelectorAll("article")];
let gezien=[];try{{gezien=JSON.parse(localStorage.getItem(sleutel))||[]}}catch(e){{}}
let n=0;for(const a of lijst)if(!gezien.includes(a.dataset.id)){{a.classList.add("nieuw");n++}}
regel.textContent="Nieuw sinds je laatste keer: "+n;
knop.onclick=()=>{{try{{localStorage.setItem(sleutel,JSON.stringify(lijst.map(a=>a.dataset.id)))}}catch(e){{regel.textContent="Je browser kon dit niet opslaan.";return}}
lijst.forEach(a=>a.classList.remove("nieuw"));regel.textContent="Nieuw sinds je laatste keer: 0"}};
</script></html>'''

def main():
    data = {"brieven": {}, "gezien": []}
    if os.path.exists("data.json"):
        with open("data.json", encoding="utf-8") as f:
            data = json.load(f)
    sinds = max(START, dt.date.today() - dt.timedelta(days=OVERLAP_DAGEN))
    gezien, mislukt = set(data["gezien"]), 0
    for doc in brieven(sinds):
        if doc["Id"] in gezien:
            continue
        titel = doc.get("Onderwerp") or doc.get("Titel") or "Zonder titel"
        try:
            gevonden = fragmenten(titel + ". " + tekst(doc))
        except Exception as fout:
            print("Niet gelezen:", doc["DocumentNummer"], fout)
            mislukt += 1
            continue  # volgende keer opnieuw proberen
        gezien.add(doc["Id"])
        if gevonden:
            data["brieven"][doc["Id"]] = {"nummer": doc["DocumentNummer"], "titel": titel,
                                          "datum": doc["Datum"][:10], "fragmenten": gevonden}
    data.update(gezien=sorted(gezien), mislukt=mislukt, bijgewerkt=f"{dt.date.today():%d-%m-%Y}")
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.makedirs("site", exist_ok=True)
    with open("site/index.html", "w", encoding="utf-8") as f:
        f.write(pagina(data))

if __name__ == "__main__":
    main()
