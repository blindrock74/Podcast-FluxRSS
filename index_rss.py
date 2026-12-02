"""Génère docs/index.html : la liste de tous les flux de docs/ (pochette, nom, URL du XML à copier).

Usage : python index_rss.py
"""
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "docs"  # publié par GitHub Pages
PAGES = "https://blindrock74.github.io/Podcast-FluxRSS/"  # adresse publique de docs/

ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]


def lire(feed):
    """Infos d'un flux : titre, pochette, source, nombre d'épisodes, dernier épisode."""
    channel = ET.parse(feed).getroot().find("channel")
    items = channel.findall("item")
    dates = [parsedate_to_datetime(d) for d in (i.findtext("pubDate") for i in items) if d]
    image = channel.find(f"{ITUNES}image")
    return {
        "slug": feed.stem,
        "titre": (channel.findtext("title") or feed.stem).strip(),
        "image": image.get("href") if image is not None else channel.findtext("image/url") or "",
        "source": channel.findtext(f"{ITUNES}author") or "",
        "episodes": len(items),
        "dernier": max(dates) if dates else None,
    }


def sans_accents(texte):
    """Clé de tri alphabétique : « Décrypteurs » avant « Devine »."""
    return "".join(c for c in unicodedata.normalize("NFD", texte.casefold())
                   if c.isalnum() or c == " ")  # accents et ponctuation ignorés


def date_fr(d):
    return f"{d.day} {MOIS[d.month - 1]} {d.year}" if d else "—"


def main():
    flux = sorted((lire(f) for f in OUT.glob("*.xml")), key=lambda f: sans_accents(f["titre"]))
    cartes = []
    for f in flux:
        url = PAGES + f["slug"] + ".xml"
        date = f["dernier"].astimezone(timezone.utc).isoformat() if f["dernier"] else ""
        cartes.append(f"""<li class="carte" data-alpha="{escape(sans_accents(f['titre']))}" data-date="{date}">
  <a href="{f['slug']}.html"><img src="{escape(f['image'])}" alt="" loading="lazy" width="96" height="96"></a>
  <div class="info">
    <h2><a href="{f['slug']}.html">{escape(f['titre'])}</a></h2>
    <p class="meta">{escape(f['source'])} · {f['episodes']} épisodes · dernier : {date_fr(f['dernier'])}</p>
    <div class="url">
      <input type="text" readonly value="{escape(url)}" aria-label="URL du flux {escape(f['titre'])}">
      <button type="button" data-url="{escape(url)}">Copier</button>
    </div>
  </div>
</li>""")

    page = f"""<!doctype html>
<html lang="fr-CA">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mes flux balados</title>
<style>
  :root {{ --fond: #fafafa; --carte: #fff; --texte: #222; --doux: #666; --bord: #ddd; --accent: #0b6bcb; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --fond: #16181b; --carte: #202328; --texte: #e8e8e8; --doux: #a0a4aa; --bord: #33373d; --accent: #5aa9f5; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: system-ui, sans-serif; max-width: 52rem; margin: 0 auto; padding: 1rem;
         line-height: 1.45; color: var(--texte); background: var(--fond); }}
  header {{ margin-bottom: 1.5rem; }}
  h1 {{ margin: 0 0 .25rem; }}
  header p {{ margin: 0; color: var(--doux); }}
  .tri {{ display: flex; gap: .4rem; align-items: center; margin-top: .75rem; color: var(--doux); font-size: .85rem; }}
  .tri button {{ font: inherit; padding: .25rem .7rem; cursor: pointer; color: var(--texte);
                background: var(--carte); border: 1px solid var(--bord); border-radius: 999px; }}
  .tri button[aria-pressed="true"] {{ color: #fff; background: var(--accent); border-color: var(--accent); }}
  ul {{ list-style: none; padding: 0; margin: 0; display: grid; gap: .75rem; }}
  .carte {{ display: flex; gap: 1rem; align-items: center; background: var(--carte);
            border: 1px solid var(--bord); border-radius: 10px; padding: .75rem; }}
  .carte img {{ display: block; width: 96px; height: 96px; border-radius: 8px; object-fit: cover; flex: none; }}
  .info {{ flex: 1; min-width: 0; }}
  h2 {{ font-size: 1.05rem; margin: 0; }}
  h2 a {{ color: inherit; text-decoration: none; }}
  h2 a:hover {{ text-decoration: underline; }}
  .meta {{ color: var(--doux); font-size: .85rem; margin: .15rem 0 .5rem; }}
  .url {{ display: flex; gap: .4rem; }}
  .url input {{ flex: 1; min-width: 0; font: .8rem ui-monospace, monospace; padding: .35rem .5rem;
               color: var(--texte); background: var(--fond); border: 1px solid var(--bord); border-radius: 6px; }}
  .url button {{ flex: none; font: inherit; font-size: .85rem; padding: .35rem .8rem; cursor: pointer;
                color: #fff; background: var(--accent); border: 0; border-radius: 6px; }}
  .url button.ok {{ background: #2e8b57; }}
  @media (max-width: 30rem) {{ .carte img {{ width: 64px; height: 64px; }} }}
</style>
</head>
<body>
<header>
  <h1>Mes flux balados</h1>
  <p>{len(flux)} flux · mis à jour le {date_fr(datetime.now())} · copiez l'URL dans votre application de balados</p>
  <div class="tri" role="group" aria-label="Trier les flux">
    Trier :
    <button type="button" data-tri="alpha" aria-pressed="true">A → Z</button>
    <button type="button" data-tri="date" aria-pressed="false">Plus récent</button>
  </div>
</header>
<ul>
{chr(10).join(cartes)}
</ul>
<script>
// Tri des cartes : A → Z / Z → A, ou plus récent / plus ancien (dernier épisode).
// Recliquer sur le bouton actif inverse l'ordre ; le choix est retenu par le navigateur.
const liste = document.querySelector("ul");
const LIBELLES = {{ alpha: ["A → Z", "Z → A"], date: ["Plus récent", "Plus ancien"] }};
let tri = {{ cle: "alpha", inverse: false }};
function trier(cle, inverse) {{
  const alpha = (a, b) => a.dataset.alpha.localeCompare(b.dataset.alpha);
  const cartes = [...liste.children];
  cartes.sort(cle === "date"
    ? (a, b) => (inverse ? a.dataset.date.localeCompare(b.dataset.date)
                         : b.dataset.date.localeCompare(a.dataset.date)) || alpha(a, b)
    : (a, b) => inverse ? alpha(b, a) : alpha(a, b));
  liste.append(...cartes);
  document.querySelectorAll("[data-tri]").forEach(b => {{
    const actif = b.dataset.tri === cle;
    b.setAttribute("aria-pressed", actif);
    b.textContent = LIBELLES[b.dataset.tri][actif && inverse ? 1 : 0];
  }});
  tri = {{ cle, inverse }};
  try {{ localStorage.setItem("tri", JSON.stringify(tri)); }} catch {{}}
}}
document.querySelectorAll("[data-tri]").forEach(b => b.addEventListener("click", () =>
  trier(b.dataset.tri, b.dataset.tri === tri.cle ? !tri.inverse : false)));
try {{
  const memo = JSON.parse(localStorage.getItem("tri"));
  if (memo && LIBELLES[memo.cle]) trier(memo.cle, !!memo.inverse);
}} catch {{}}

document.addEventListener("click", async (e) => {{
  const b = e.target.closest("button[data-url]");
  if (!b) return;
  const input = b.previousElementSibling;
  try {{
    await navigator.clipboard.writeText(b.dataset.url);
  }} catch {{
    input.select();
    document.execCommand("copy");
  }}
  b.textContent = "Copié ✓";
  b.classList.add("ok");
  setTimeout(() => {{ b.textContent = "Copier"; b.classList.remove("ok"); }}, 1500);
}});
document.addEventListener("focusin", (e) => {{ if (e.target.matches(".url input")) e.target.select(); }});
</script>
</body>
</html>
"""
    (OUT / "index.html").write_text(page, "utf-8")
    print(f"OK : index.html ({len(flux)} flux)")


if __name__ == "__main__":
    main()
