---
name: gemini-media-gen
description: Erzeuge Bilder, Videos oder Musik/Audio über die Google AI Studio / Gemini API (Nano Banana Bildmodelle, Veo für Video, Lyria 3 für Musik). Nutze diesen Skill IMMER, wenn der Nutzer nach KI-generierten Bildern, Videos, Clips, Musikstücken, Sound oder Audio fragt und dabei Google AI Studio, Gemini, Nano Banana, Imagen, Veo oder Lyria erwähnt — oder auch wenn er nur "generier mir ein Bild/Video/Song mit der Gemini API" sagt, ohne den genauen Modellnamen zu kennen. Auch relevant bei Fragen zu API-Keys für Google AI Studio, Bild-zu-Video, Text-zu-Video, Multi-Turn-Bildbearbeitung oder Songtexten mit [Verse]/[Chorus]-Tags.
---

# Gemini Media Generation (Bild, Video, Musik)

Dieser Skill kapselt die drei Google-AI-Studio-Endpunkte für generative Medien: Bilder (Nano-Banana-Modelle über die Interactions API), Video (Veo, asynchron über `predictLongRunning`) und Musik (Lyria 3 über die Interactions API). Details zu Modellen, Parametern und exakten Request-/Response-Formaten stehen in `references/api_reference.md` — lies die Datei, bevor du von den Defaults abweichst oder ein Problem debuggst, das über "Key fehlt" hinausgeht.

## Voraussetzungen

Der Nutzer braucht einen API-Key von https://aistudio.google.com/apikey. Der Key muss als Umgebungsvariable `GEMINI_API_KEY` (oder `GOOGLE_API_KEY`) gesetzt sein, bevor eines der Skripte läuft:

```bash
export GEMINI_API_KEY="..."
```

Frag nach dem Key, falls er nicht gesetzt ist — versuch nicht, ihn zu erraten oder in Dateien zu suchen, die nicht explizit dafür genannt wurden. Wenn der Key in der Session schon als Umgebungsvariable vorhanden ist, einfach weiterverwenden.

## Welches Skript für was

| Wunsch des Nutzers | Skript | Typische Laufzeit |
|---|---|---|
| Bild aus Text erzeugen oder ein vorheriges Bild bearbeiten | `scripts/generate_image.py` | Sekunden |
| Video aus Text oder aus einem Startbild erzeugen | `scripts/generate_video.py` | 1–6 Minuten (asynchron, Skript pollt selbst) |
| Musikstück, Jingle, Loop oder Song mit Strophen/Refrain erzeugen | `scripts/generate_music.py` | Sekunden bis ~1 Minute |

Alle drei sind eigenständige Python-Skripte ohne externe Abhängigkeiten (nur Standardbibliothek), also läuft `python3 scripts/<name>.py --help` überall, wo Python 3 verfügbar ist.

## Bilder

```bash
python3 scripts/generate_image.py "eine Katze im Astronautenanzug auf dem Mond, digitale Illustration" --out katze.png
```

Standardmodell ist `gemini-3.1-flash-image` (Nano Banana 2) — das ist für die meisten Fälle die richtige Wahl. Wichtig: **Imagen-Modelle (`imagen-4.0-*`) gelten laut Google als abgekündigt (Stichtag 17. August 2026)** — schlage sie nicht als Standard vor, auch wenn der Nutzer explizit "Imagen" sagt; erwähne kurz, dass Nano Banana der aktuelle Nachfolger ist, und frag nach, ob er trotzdem das alte Modell versuchen will.

Für Bildbearbeitung/Variationen auf Basis eines vorherigen Ergebnisses: die `interaction id`, die das Skript nach jedem Lauf ausgibt, mit `--previous-id` an den nächsten Aufruf übergeben. Das ist der Multi-Turn-Mechanismus der Interactions API — jeder neue Prompt baut dann auf dem vorherigen Bild auf, statt bei null anzufangen.

Für höhere Qualität bei komplexen/anspruchsvollen Motiven (z. B. viel Text im Bild, mehrere Referenzbilder kombinieren) `--model gemini-3-pro-image` verwenden; für Masse/Geschwindigkeit `--model gemini-3.1-flash-lite-image`.

## Video

```bash
python3 scripts/generate_video.py "Drohnenflug über einen nebligen Bergwald bei Sonnenaufgang" --out clip.mp4
```

Das Skript startet den Job, pollt automatisch alle 10 Sekunden und lädt das fertige Video herunter — das dauert typischerweise 1–6 Minuten, sag das dem Nutzer vorher, damit er nicht denkt, es hängt. Für Bild-zu-Video (ein Standbild wird animiert) `--image pfad/zum/bild.png` übergeben; das erzwingt automatisch 8 Sekunden Dauer, weil Veo das für Referenzbilder verlangt.

Auflösung `4k` ist nur mit 8 Sekunden Dauer kombinierbar. Hochformat (`9:16`) eignet sich für Social-Media-Clips, Querformat (`16:9`, Standard) für klassisches Video.

## Musik/Audio

```bash
python3 scripts/generate_music.py "entspannter Lo-Fi-Hip-Hop, 90 BPM, Regen im Hintergrund, ohne Gesang" --out track.mp3
```

Für kurze Clips/Loops reicht `lyria-3-clip-preview` (Standard, ~30s). Für einen vollständigen Song mit Struktur `--model lyria-3-pro-preview` verwenden und den Prompt mit `[Verse]`, `[Chorus]`, `[Bridge]`-Tags plus Songtext strukturieren, z. B.:

```bash
python3 scripts/generate_music.py "Akustik-Folk-Song über den Herbst. [Verse] Die Blätter fallen leise... [Chorus] Herbstwind trägt mich fort..." --model lyria-3-pro-preview --out song.mp3
```

Sprache der Lyrics richtet sich nach der Sprache des Prompts — auf Deutsch texten funktioniert also direkt, ohne das extra anzugeben.

## Nach der Generierung

Liefer das Ergebnis dem Nutzer aus (Bild/Video/Audio-Datei), statt nur den Dateipfad zu nennen — bei Cowork z. B. über den Datei-Versand-Mechanismus der Umgebung. Wenn ein Lauf fehlschlägt, gib die Fehlermeldung aus Google's Response wörtlich weiter (die Skripte tun das bereits) statt sie zu paraphrasieren — sie enthält meistens den eigentlichen Grund (Kontingent, Policy-Verstoß im Prompt, falscher Modellname).

Bei wiederholten `RESOURCE_EXHAUSTED`-Fehlern: kurz erklären, dass Google AI Studio Free-Tier-Kontingente hat, die sich täglich zurücksetzen bzw. per Billing-Projekt erhöht werden können — nicht einfach x-mal automatisch retryen.
