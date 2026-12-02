"""Génère <balado>.xml (RSS 2.0 + iTunes) et <balado>.html pour chaque balado OHdio de emissions.txt.

Usage : python ohdio_rss.py
"""
import re
import json
import math
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime
from email.utils import format_datetime
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from titres import titre_episode, titres_a_corriger


BASE = "https://ici.radio-canada.ca"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
PAUSE = 1.0  # secondes entre deux requêtes
REESSAI_JOURS = 30  # délai avant de réessayer un audio introuvable
PAUSE_HEAD = 0.2  # secondes entre deux requêtes HEAD (taille des fichiers, sur Akamai)
MEDIA_API = ("https://services.radio-canada.ca/media/validation/v2/?appCode=medianet"
             "&connectionType=hd&deviceType=ipad&multibitrate=true&output=json"
             "&tech=progressive&idMedia={}")

HERE = Path(__file__).parent
OUT = HERE / "docs"  # publié par GitHub Pages
CACHE_FILE = HERE / "cache_audio.json"

SOURCE_DOMAINE = "radio-canada.ca"  # URL de emissions.txt traitées par ce script


def emissions():
    """URL de emissions.txt appartenant à ce site (lignes vides et # ignorées)."""
    urls = []
    for ligne in (HERE / "emissions.txt").read_text("utf-8").splitlines():
        ligne = ligne.strip()
        if ligne and not ligne.startswith("#"):
            hote = urlsplit(ligne).hostname or ""
            if hote == SOURCE_DOMAINE or hote.endswith("." + SOURCE_DOMAINE):
                urls.append(ligne)
    return urls


MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req) as r:
        return r.read().decode("utf-8")


def page_data(path, number):
    """Lit l'état JSON embarqué (window._rcState_) d'une page de la liste."""
    html = get(f"{BASE}{path}?pageNumber={number}")
    start = html.index("{", html.index("window._rcState_"))
    state, _ = json.JSONDecoder().raw_decode(html, start)
    return state["pages"]["pages"][path]["data"]


def fetch_pages(path, first):
    """Tous les épisodes d'une liste paginée (émission ou saison)."""
    pagination = first["pagination"]
    pages = math.ceil(pagination["totalCount"] / pagination["pageSize"])
    print(f"{pagination['totalCount']} épisodes sur {pages} pages")
    episodes = list(first["episodes"])
    for n in range(2, pages + 1):
        time.sleep(PAUSE)
        print(f"page {n}/{pages}")
        episodes += page_data(path, n)["episodes"]
    return episodes


def fetch_all(path, first):
    """Épisodes de l'émission ; si c'est un balado par saisons, parcourt toutes les saisons.

    La page principale d'un balado par saisons ne liste que la saison courante,
    mais ses filtres donnent l'URL de chaque saison.
    """
    saisons = [f["url"] for f in first.get("filters") or []
               if re.search(r"/saison-\d+$", f.get("url") or "")]
    if not saisons or re.search(r"/saison-\d+$", path):
        return first["program"], fetch_pages(path, first)
    episodes = {}
    for url in saisons:
        spath = "/ohdio" + url
        numero = re.search(r"saison-(\d+)$", url).group(1)
        print(f"-- saison {numero}")
        time.sleep(PAUSE)
        data = first if spath == path else page_data(spath, 1)
        for ep in fetch_pages(spath, data):
            ep.setdefault("season", numero)
            episodes[ep["globalId"]["id"]] = ep
    return first["program"], list(episodes.values())


def resolve_audio(episodes):
    """mediaId -> URL du fichier audio direct, avec cache sur disque.

    Retourne seulement les épisodes qui ont un audio (les autres sont sautés).
    """
    cache = json.loads(CACHE_FILE.read_text("utf-8")) if CACHE_FILE.exists() else {}
    gardes = []
    for i, ep in enumerate(episodes, 1):
        if not ep.get("mediaIds"):
            print(f"audio {i}/{len(episodes)} : SAUTÉ, pas d'audio : {ep['title']}")
            continue
        media_id = str(ep["mediaIds"][0])
        entree = cache.get(media_id)
        if isinstance(entree, dict):  # échec connu : {"introuvable": "AAAA-MM-JJ"}
            depuis = date.fromisoformat(entree["introuvable"])
            if (date.today() - depuis).days < REESSAI_JOURS:
                continue  # sauté en silence jusqu'à la prochaine tentative
            entree = None
        if entree is None:
            print(f"audio {i}/{len(episodes)} : {ep['title']}")
            try:
                url = json.loads(get(MEDIA_API.format(media_id))).get("url")
            except Exception as e:  # erreur réseau : pas notée, on réessaiera
                print(f"   erreur : {e}")
                time.sleep(PAUSE)
                continue
            time.sleep(PAUSE)
            if not url:  # noté dans le cache, réessayé après REESSAI_JOURS
                print("   SAUTÉ, audio introuvable")
                cache[media_id] = {"introuvable": date.today().isoformat()}
                CACHE_FILE.write_text(json.dumps(cache, indent=1), "utf-8")
                continue
            cache[media_id] = url
            CACHE_FILE.write_text(json.dumps(cache, indent=1), "utf-8")
        ep["audio"] = cache[media_id]
        gardes.append(ep)
    return gardes


def known_lengths(feed):
    """URL audio -> taille déjà connue dans le flux existant (les length="0" sont ignorés)."""
    if not feed.exists():
        return {}
    return {enc.get("url"): enc.get("length")
            for enc in ET.parse(feed).iter("enclosure")
            if enc.get("length", "0") != "0"}


def head_length(url):
    """Taille du fichier audio en octets (Content-Length d'une requête HEAD), "0" en cas d'échec."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.headers.get("Content-Length", "0")
    except Exception as e:  # length="0" : on réessaiera au prochain lancement
        print(f"   taille introuvable : {e}")
        return "0"


def resolve_lengths(episodes, feed):
    """Ajoute ep["length"] : reprise du flux existant, sinon requête HEAD."""
    known = known_lengths(feed)
    for i, ep in enumerate(episodes, 1):
        ep["length"] = known.get(ep["audio"])
        if not ep["length"]:
            print(f"taille {i}/{len(episodes)} : {ep['title']}")
            ep["length"] = head_length(ep["audio"])
            time.sleep(PAUSE_HEAD)


def prepare(ep):
    ep["date"] = datetime.fromisoformat(ep["broadcastedFirstTimeAt"].replace("Z", "+00:00"))
    ep["link"] = BASE + "/ohdio" + ep["url"]
    ep["seconds"] = ep["duration"]["durationInSeconds"]


def hms(seconds):
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def write_rss(path, slug, program, episodes, image):
    items = []
    for ep in episodes:
        season = f"\n      <itunes:season>{ep['season']}</itunes:season>" if ep.get("season") else ""
        items.append(f"""    <item>
      <title>{escape(titre_episode(re.sub(r'<[^>]+>', '', ep['title'])))}</title>
      <link>{escape(ep['link'])}</link>
      <guid isPermaLink="false">ohdio-{ep['globalId']['id']}</guid>
      <pubDate>{format_datetime(ep['date'])}</pubDate>
      <description>{escape(ep['summary'] or '')}</description>
      <enclosure url="{escape(ep['audio'])}" length="{ep['length']}" type="audio/mp4"/>
      <itunes:duration>{ep['seconds']}</itunes:duration>{season}
      <itunes:explicit>false</itunes:explicit>
    </item>""")

    email = (program.get("contact") or {}).get("email")
    email_xml = f"\n      <itunes:email>{escape(email)}</itunes:email>" if email else ""

    rss = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{escape(program['title'])}</title>
    <link>{BASE}{path}</link>
    <description>{escape(program['summary'] or '')}</description>
    <language>fr-ca</language>
    <copyright>Radio-Canada</copyright>
    <lastBuildDate>{format_datetime(datetime.now().astimezone())}</lastBuildDate>
    <image>
      <url>{escape(image)}</url>
      <title>{escape(program['title'])}</title>
      <link>{BASE}{path}</link>
    </image>
    <itunes:image href="{escape(image)}"/>
    <itunes:author>Radio-Canada</itunes:author>
    <itunes:owner>
      <itunes:name>Radio-Canada</itunes:name>{email_xml}
    </itunes:owner>
    <itunes:category text="Comedy"/>
    <itunes:explicit>false</itunes:explicit>
    <itunes:type>episodic</itunes:type>
{chr(10).join(items)}
  </channel>
</rss>
"""
    (OUT / f"{slug}.xml").write_text(rss, "utf-8")


def write_html(slug, program, episodes, image):
    blocks = []
    for ep in episodes:
        d = ep["date"]
        blocks.append(f"""<article>
  <h2><a href="{escape(ep['link'])}">{escape(titre_episode(ep['title']))}</a></h2>
  <p class="meta">{d.day} {MOIS[d.month - 1]} {d.year} · {hms(ep['seconds'])}</p>
  <div class="desc">{ep['summary'] or ''}</div>
  <audio controls preload="none" src="{escape(ep['audio'])}"></audio>
  <p class="dl"><a href="{escape(ep['audio'])}">Télécharger l'audio</a></p>
</article>""")

    page = f"""<!doctype html>
<html lang="fr-CA">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(program['title'])}</title>
<style>
  body {{ font-family: system-ui, sans-serif; max-width: 46rem; margin: 0 auto; padding: 1rem;
         line-height: 1.5; color: #222; background: #fafafa; }}
  header {{ display: flex; gap: 1rem; align-items: center; margin-bottom: 2rem; }}
  header img {{ width: 120px; height: 120px; border-radius: 8px; }}
  h1 {{ margin: 0; }}
  article {{ background: #fff; border: 1px solid #ddd; border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }}
  h2 {{ font-size: 1.1rem; margin: 0 0 .25rem; }}
  h2 a {{ color: inherit; }}
  .meta {{ color: #666; margin: 0 0 .5rem; font-size: .9rem; }}
  .desc p {{ margin: .25rem 0; }}
  audio {{ width: 100%; margin-top: .5rem; }}
  .dl {{ margin: .25rem 0 0; font-size: .85rem; }}
</style>
</head>
<body>
<header>
  <img src="{escape(image)}" alt="">
  <div>
    <h1>{escape(program['title'])}</h1>
    <p>{len(episodes)} épisodes · <a href="{slug}.xml">Flux RSS</a></p>
  </div>
</header>
{chr(10).join(blocks)}
</body>
</html>
"""
    (OUT / f"{slug}.html").write_text(page, "utf-8")


def traiter(url):
    path = urlsplit(url).path.rstrip("/")  # /ohdio/balados/9887/la-journee-est-encore-jeune
    parts = path.split("/")
    slug = parts[-1]  # la-journee-est-encore-jeune
    if re.fullmatch(r"saison-\d+", slug):  # .../histoires-enquete-.../saison-9
        slug = f"{parts[-2]}-{slug}"
    print(f"== {slug}")
    first = page_data(path, 1)
    feed = OUT / f"{slug}.xml"
    avec_audio = [ep for ep in first["episodes"] if ep.get("mediaIds")]
    if avec_audio and feed.exists():
        newest = max(avec_audio, key=lambda ep: ep["broadcastedFirstTimeAt"])
        contenu = feed.read_text("utf-8")
        if (f"<guid isPermaLink=\"false\">ohdio-{newest['globalId']['id']}</guid>" in contenu
                and 'length="0"' not in contenu
                and not titres_a_corriger(feed)):
            print(f"Déjà à jour (dernier épisode : {newest['title']})")
            return
    program, episodes = fetch_all(path, first)
    for ep in episodes:
        prepare(ep)
    episodes.sort(key=lambda ep: ep["date"], reverse=True)
    episodes = resolve_audio(episodes)
    resolve_lengths(episodes, feed)
    image = program["picture"]["pattern"].replace("{width}", "1400").replace("{ratio}", "1x1")
    write_rss(path, slug, program, episodes, image)
    write_html(slug, program, episodes, image)
    print(f"OK : {slug}.xml et {slug}.html ({len(episodes)} épisodes)")


def main():
    for url in emissions():
        traiter(url)


if __name__ == "__main__":
    main()
