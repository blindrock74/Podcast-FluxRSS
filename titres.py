"""Titres d'épisodes communs aux générateurs de flux (ohdio_rss.py, qub_rss.py)."""
import re
import xml.etree.ElementTree as ET

# Le scrobbler de YouTube Music (PC) prend le « : » pour un séparateur artiste/titre :
# « 1er décembre 1955 : Rosa Parks... » donnait l'artiste « 1er décembre 1955 ».
# On remplace donc le deux-points par un tiret, espaces (y compris &nbsp;) normalisés.
SEPARATEUR = " - "
_DEUX_POINTS = re.compile(r"(?:\s|&nbsp;|&#160;)*:(?:\s|&nbsp;|&#160;)*")


def titre_episode(titre):
    """Titre d'épisode (item/title) sans deux-points."""
    return _DEUX_POINTS.sub(SEPARATEUR, titre).strip()


def titres_a_corriger(feed):
    """Vrai si un item/title du flux existant contient encore un deux-points."""
    if not feed.exists():
        return False
    return any(":" in (item.findtext("title") or "")
               for item in ET.parse(feed).getroot().iter("item"))
