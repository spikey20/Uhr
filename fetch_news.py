#!/usr/bin/env python3
"""Holt aktuelle Schlagzeilen und die "tagesschau in 100 Sekunden" und schreibt alles nach news.json.

Das Skript läuft alle 30 Minuten in GitHub Actions (siehe news.yml). Die Uhr-Seite
liest anschließend nur news.json. So braucht der alte Browser auf dem Tablet
keine Verbindung zu den Nachrichtenseiten.
"""
import calendar
import html
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime

# Orte, die für die Region Mainz zählen. Sie filtern nur den Ersatz-Feed unten.
REGION = [
    "mainz", "rheinland-pfalz", "rheinhessen", "pfalz", "koblenz", "trier",
    "ludwigshafen", "kaiserslautern", "worms", "bingen", "eifel", "mosel",
    "hunsrück", "westerwald", "wiesbaden", "speyer", "landau", "neuwied",
    "bad kreuznach", "mainz-bingen", "nahe", "rhein-lahn",
]

# Jede Gruppe hat einen Namen und eine Liste von Quellen. Es zählt die erste
# Quelle, die Schlagzeilen liefert. Eine Quelle ist (Adresse, Filterwörter).
GRUPPEN = [
    ("Deutschland", [
        ("https://www.tagesschau.de/inland/index~rss2.xml", None),
    ]),
    ("Welt", [
        ("https://www.tagesschau.de/ausland/index~rss2.xml", None),
    ]),
    ("Mainz & Region", [
        ("https://www.swr.de/~rss/swraktuell/swraktuell-rp-100.xml", None),
        ("https://www.tagesschau.de/inland/regional/rheinlandpfalz/index~rss2.xml", None),
        ("https://www.swr.de/~rss/swraktuell/swraktuell-100.xml", REGION),
    ]),
]

# "tagesschau in 100 Sekunden": Video über die Tagesschau-Schnittstelle,
# Ton über den Podcast-Feed (Ersatz, falls kein Video gefunden wird).
TS100_API = "https://www.tagesschau.de/api2u/channels/"
TS100_AUDIO = "https://www.tagesschau.de/multimedia/sendung/tagesschau_in_100_sekunden/podcast-ts100-audio-100~podcast.xml"
TS100_SEITE = "https://www.tagesschau.de/tagesschau_in_100_sekunden/"
# Reihenfolge der Videoqualität: zuerst gewünscht, dann Ersatz.
# Ruckelt das Video auf dem alten Tablet, "h264m" an die erste Stelle setzen.
QUALITAET = ["h264xl", "h264l", "h264m", "h264s"]

PRO_GRUPPE = 6          # Schlagzeilen je Gruppe
MAX_LAENGE = 160        # längere Schlagzeilen werden gekürzt
AUSGABE = "news.json"
MAX_ALTER = 6 * 3600    # nach 6 Stunden wird die Datei auch ohne neue Meldungen erneuert
ZEITFORMAT = "%Y-%m-%dT%H:%M:%SZ"


def lokal(tag):
    return tag.rsplit("}", 1)[-1]


def kind_text(element, *namen):
    for kind in element:
        if lokal(kind.tag) in namen and kind.text and kind.text.strip():
            return kind.text
    return ""


def sauber(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def https(url):
    """Die Seite läuft über https, also müssen auch Videos über https geladen werden."""
    if isinstance(url, str) and url.startswith("http://"):
        return "https://" + url[len("http://"):]
    return url


def laden(url):
    anfrage = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (compatible; Uhr-Display)"}
    )
    with urllib.request.urlopen(anfrage, timeout=25) as antwort:
        return antwort.read()


def schlagzeilen(url, filter_woerter):
    wurzel = ET.fromstring(laden(url))
    ergebnis = []
    for element in wurzel.iter():
        if lokal(element.tag) not in ("item", "entry"):
            continue
        titel = sauber(kind_text(element, "title"))
        if not titel:
            continue
        if filter_woerter:
            text = (titel + " " + sauber(kind_text(element, "description", "summary"))).lower()
            if not any(wort in text for wort in filter_woerter):
                continue
        if len(titel) > MAX_LAENGE:
            titel = titel[: MAX_LAENGE - 1].rstrip() + "…"
        if titel not in ergebnis:
            ergebnis.append(titel)
    return ergebnis


def ts100_video():
    """Sucht in der Schnittstelle den Kanal "tagesschau in 100 Sekunden" und nimmt das Video."""
    daten = json.loads(laden(TS100_API).decode("utf-8"))
    for kanal in daten.get("channels", []):
        titel = str(kanal.get("title", ""))
        if "100" not in titel or "sekunden" not in titel.lower():
            continue
        streams = kanal.get("streams") or {}
        for qualitaet in QUALITAET:
            if streams.get(qualitaet):
                return {"url": https(streams[qualitaet]), "title": sauber(titel), "date": kanal.get("date")}
    return None


def ts100_audio():
    """Neueste Folge aus dem Audio-Podcast, als Ersatz für das Video."""
    wurzel = ET.fromstring(laden(TS100_AUDIO))
    for element in wurzel.iter():
        if lokal(element.tag) != "item":
            continue
        for kind in element:
            if lokal(kind.tag) == "enclosure" and kind.get("url"):
                datum = None
                try:
                    datum = parsedate_to_datetime(kind_text(element, "pubDate")) \
                        .astimezone(timezone.utc).strftime(ZEITFORMAT)
                except Exception:
                    pass
                return {"url": https(kind.get("url")), "title": sauber(kind_text(element, "title")), "date": datum}
    return None


def hole_ts100(alt):
    video = audio = None
    try:
        video = ts100_video()
        print("tagesschau in 100 Sekunden: Video %s" % ("gefunden" if video else "nicht gefunden"))
    except Exception as fehler:
        print("tagesschau in 100 Sekunden: Fehler beim Video: %s" % fehler, file=sys.stderr)
    try:
        audio = ts100_audio()
        print("tagesschau in 100 Sekunden: Ton %s" % ("gefunden" if audio else "nicht gefunden"))
    except Exception as fehler:
        print("tagesschau in 100 Sekunden: Fehler beim Ton: %s" % fehler, file=sys.stderr)

    if not video and not audio:
        print("tagesschau in 100 Sekunden: behalte alte Daten")
        return alt
    quelle = video or audio
    return {
        "title": quelle["title"] or "tagesschau in 100 Sekunden",
        "date": quelle["date"],
        "video": video["url"] if video else None,
        "audio": audio["url"] if audio else None,
        "page": TS100_SEITE,
    }


def alte_datei():
    try:
        with open(AUSGABE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def mischen(gruppen):
    """Wechselt die Gruppen ab: Deutschland, Welt, Mainz, Deutschland, ..."""
    liste = []
    for i in range(PRO_GRUPPE):
        for name, titel in gruppen:
            if i < len(titel):
                liste.append({"c": name, "t": titel[i]})
    return liste


def main():
    alt = alte_datei()
    alte_meldungen = alt.get("items", [])
    gruppen = []

    for name, quellen in GRUPPEN:
        titel = []
        for url, filter_woerter in quellen:
            try:
                titel = schlagzeilen(url, filter_woerter)
            except Exception as fehler:
                print("%s: Fehler bei %s: %s" % (name, url, fehler), file=sys.stderr)
                titel = []
                continue
            if titel:
                print("%s: %d Meldungen aus %s" % (name, len(titel), url))
                break
            print("%s: keine passenden Meldungen in %s" % (name, url), file=sys.stderr)
        if not titel:
            titel = [m["t"] for m in alte_meldungen if m.get("c") == name]
            print("%s: behalte %d alte Meldungen" % (name, len(titel)))
        gruppen.append((name, titel[:PRO_GRUPPE]))

    neu = mischen(gruppen)
    if not neu:
        print("Keine Nachrichten gefunden, news.json bleibt unverändert.", file=sys.stderr)
        sys.exit(1)

    ts100 = hole_ts100(alt.get("ts100"))

    alter_in_s = 10 ** 9
    try:
        alter_in_s = time.time() - calendar.timegm(time.strptime(alt["updated"], ZEITFORMAT))
    except Exception:
        pass

    if neu == alte_meldungen and ts100 == alt.get("ts100") and alter_in_s < MAX_ALTER:
        print("Keine Änderung, nichts zu speichern.")
        return

    daten = {"updated": time.strftime(ZEITFORMAT, time.gmtime()), "items": neu}
    if ts100:
        daten["ts100"] = ts100
    with open(AUSGABE, "w", encoding="utf-8") as f:
        json.dump(daten, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print("news.json mit %d Meldungen geschrieben." % len(neu))


if __name__ == "__main__":
    main()
