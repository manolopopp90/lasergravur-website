# Google AI Studio (Gemini API) – Media Generation Reference

Stand: August 2026. Die Modell- und Endpunktnamen ändern sich bei Google öfter als bei den meisten APIs — prüfe im Zweifel https://ai.google.dev/gemini-api/docs, bevor du dich auf diese Tabelle verlässt.

## Auth

Alle Requests brauchen einen API-Key aus [Google AI Studio](https://aistudio.google.com/apikey), gesendet als Header:

```
x-goog-api-key: $GEMINI_API_KEY
```

Die Skripte in `scripts/` lesen den Key aus der Umgebungsvariable `GEMINI_API_KEY` (Fallback: `GOOGLE_API_KEY`).

## Bilder — Interactions API (empfohlen)

Google hat die alte `generateContent`-Bildgenerierung zugunsten der neuen **Interactions API** abgelöst. Sie ist GA (general availability) und deckt Bild, Audio und (teilweise) Video über einen einzigen Endpunkt ab.

```
POST https://generativelanguage.googleapis.com/v1beta/interactions
```

Modelle ("Nano Banana"-Familie):

| Modell-ID | Einsatzzweck |
|---|---|
| `gemini-3.1-flash-lite-image` | am schnellsten/günstigsten, nur 1K |
| `gemini-3.1-flash-image` | Allrounder, bis 4K |
| `gemini-3-pro-image` | Premium, komplexe visuelle Aufgaben |
| `gemini-2.5-flash-image` | Legacy — nur falls explizit gewünscht |

**Wichtig:** Die eigenständigen **Imagen**-Modelle (`imagen-4.0-*`) wurden laut Google-Doku am 17. August 2026 abgekündigt/abgeschaltet. Verwende für neue Bildgenerierung standardmäßig `gemini-3.1-flash-image` (Nano Banana 2) statt Imagen, außer der Nutzer verlangt explizit ein Imagen-Modell und bestätigt, dass er weiß, dass es evtl. nicht mehr verfügbar ist.

Request:

```json
{
  "model": "gemini-3.1-flash-image",
  "input": [
    {"type": "text", "text": "Beschreibung des gewünschten Bildes"}
  ]
}
```

Für Bild-Edits/Multi-Turn: `previous_interaction_id` mitschicken, um auf einer vorherigen Interaction aufzubauen.

Response — **wichtig, mit echtem API-Key gegengetestet (August 2026):** Google's Doku zeigt ein Convenience-Feld `output_image` direkt auf oberster Ebene, tatsächlich liefert die API das Bild aber verschachtelt in `steps[].content[]` (im letzten Step vom Typ `model_output`):

```json
{
  "id": "...",
  "status": "completed",
  "steps": [
    {"type": "thought", "signature": "..."},
    {
      "type": "model_output",
      "content": [
        {"type": "image", "data": "<base64>", "mime_type": "image/jpeg"}
      ]
    }
  ]
}
```

`scripts/generate_image.py` prüft deshalb beide Stellen (erst `output_image` oben, dann `steps[].content[]`), damit es weiterläuft, falls Google das Schema wieder ändert. Gleiches gilt vermutlich für `output_audio` bei Lyria — `scripts/generate_music.py` macht es genauso.

Alle generierten Bilder tragen ein unsichtbares SynthID-Wasserzeichen.

## Video — Veo

Zwei Wege existieren aktuell parallel in Googles Doku; beide funktionieren, aber der `predictLongRunning`-Weg ist besser dokumentiert und deshalb im Skript umgesetzt:

```
POST https://generativelanguage.googleapis.com/v1beta/models/veo-3.1-generate-preview:predictLongRunning
```

Videogenerierung ist **asynchron** (Long-Running Operation) — der erste Call liefert nur einen Operation-Namen, den man pollen muss.

Request:

```json
{
  "instances": [{"prompt": "Beschreibung der Videoszene"}],
  "parameters": {
    "aspectRatio": "16:9",
    "resolution": "720p",
    "durationSeconds": 8
  }
}
```

**Getestet mit echtem Key:** `durationSeconds` muss eine JSON-Zahl sein (`8`), nicht ein String (`"8"`) — als String liefert die API einen `400 INVALID_ARGUMENT` ("The value type for durationSeconds needs to be a number"), obwohl Google's eigene Doku-Beispiele es als String zeigen.

| Parameter | Werte | Hinweis |
|---|---|---|
| `aspectRatio` | `16:9` (Standard), `9:16` | Quer- vs. Hochformat |
| `resolution` | `720p` (Standard), `1080p`, `4k` | `4k` nur bei 8s Dauer |
| `durationSeconds` | `4`, `6`, `8` | 1080p/4k oder Referenzbilder erfordern `8` |

Polling:

```
GET https://generativelanguage.googleapis.com/v1beta/{operation_name}
```
bis `"done": true`; das fertige Video liegt dann unter `response.generateVideoResponse.generatedSamples[0].video.uri`.

Bild-zu-Video: `image`-Feld in `instances[0]` mit `{"bytesBase64Encoded": "...", "mimeType": "image/png"}`. Video-Erweiterung: `video`-Feld. Referenzbilder: `referenceImages` (bis zu 3).

Die neue Interactions API unterstützt Video ebenfalls über `video_config.task` (`text_to_video`, `image_to_video`, `reference_to_video`, `edit`) und liefert das Ergebnis in `output_video`. Falls das Veo-`predictLongRunning`-Skript in Zukunft nicht mehr funktioniert, ist das der Migrationspfad.

## Musik/Audio — Lyria 3

Auch über die Interactions API, aber synchron per REST (kein Streaming nötig für einfache Clips — Streaming-Variante heißt "Lyria RealTime" und ist separat).

```
POST https://generativelanguage.googleapis.com/v1beta/interactions
```

| Modell-ID | Zweck | Dauer | Format |
|---|---|---|---|
| `lyria-3-clip-preview` | kurze Clips, Loops, Previews | ~30s | MP3 |
| `lyria-3-pro-preview` | vollständige Songs (Strophe/Refrain/Bridge) | ~2min | MP3/WAV |

Request:

```json
{
  "model": "lyria-3-pro-preview",
  "input": "Textprompt: Genre, Stimmung, Instrumente, BPM, ggf. [Verse]/[Chorus]-Tags mit Lyrics"
}
```

Response enthält `output_audio.data` (base64) und `output_audio.mime_type`.

## Fehlerbehandlung, die alle drei Skripte gemeinsam haben

- HTTP-Fehler (4xx/5xx) → Response-Body ausgeben, da Google dort meist eine sprechende `error.message` liefert (z.B. abgelaufener Key, falsches Modell, Kontingent aufgebraucht).
- Fehlender API-Key → klare Fehlermeldung mit Hinweis auf `GEMINI_API_KEY`, statt einer kryptischen 401-Antwort.
- Rate Limits / `RESOURCE_EXHAUSTED` → Hinweis, dass Google AI Studio Free-Tier-Kontingente hat und man ggf. etwas warten oder auf ein Billing-Projekt wechseln muss.
