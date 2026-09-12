# Baustein für deinen Agenten (in CLAUDE.md / AGENTS.md einfügen)

Damit ein Agent Punktwolken zuverlässig auswertet, braucht er drei Dinge:
**einen Blick auf die Wolke**, **Zahlen zum Gesehenen** und **eine feste
Reihenfolge**. Der folgende Block liefert genau das – unverändert in die
Instruktionsdatei des Agenten kopieren und die Pfade anpassen.

---

## Punktwolken (LAS/LAZ/E57/PLY) – verbindliche Vorgehensweise

Werkzeug: `tools/pcview/pcview.py` (venv: `tools/pcview/.venv`).
Niemals versuchen, eine Punktwolke direkt als Zahlen zu lesen oder komplett in
den Speicher zu laden. Stattdessen immer rendern und das Bild ansehen.

**Schritt 1 – Orientieren (immer zuerst):**
```bash
.venv/bin/python tools/pcview/pcview.py info WOLKE --auto-rotate
```
Liefert Ausdehnung, Einheiten-Warnung, Drehwinkel, erkannte Geschosse und
vorgeschlagene Schnitthöhen. Diese Werte in allen weiteren Schritten verwenden.

**Schritt 2 – Ansehen:**
```bash
.venv/bin/python tools/pcview/pcview.py overview WOLKE -o out/overview.png --auto-rotate
```
Das erzeugte PNG **tatsächlich öffnen/anschauen** (Read-Tool), bevor irgendeine
Aussage über Räume, Wände oder Geschosse getroffen wird.

**Schritt 3 – Grundriss je Geschoss:**
```bash
.venv/bin/python tools/pcview/pcview.py plan WOLKE -o out/plan_L0.png \
    --auto-rotate --level 0 --mode binary --min-pts 3 --raw
```
Bild ansehen, Wandachsen aus dem Bild ablesen, Koordinaten über die
JSON-Datei (`out/plan_L0.json`) umrechnen.

**Schritt 4 – Schnitte:**
```bash
.venv/bin/python tools/pcview/pcview.py section WOLKE -o out/schnitt_y5.png \
    --auto-rotate --axis y --at <lokale Y-Koordinate> --thick 0.3
```
`--at` immer in **lokalen** Koordinaten aus Schritt 1/3 angeben, nie in
Weltkoordinaten.

**Schritt 5 – Details:** Unklare Stellen mit
`--bbox XMIN YMIN XMAX YMAX --res 0.01` heranzoomen statt zu raten.

### Regeln
- `--auto-rotate` in **jedem** Aufruf derselben Wolke – sonst passen Grundriss
  und Schnitt nicht zusammen.
- Erst rendern, dann behaupten. Keine Aussage über Geometrie ohne ein Bild,
  das sie zeigt.
- Maße nie aus dem Bild schätzen: Pixel über `raster.pixel_to_world` aus der
  JSON-Datei in Meter umrechnen.
- Bei > 20 Mio. Punkten zuerst mit `--stride 20` eine Vorschau rendern, dann
  gezielt fein.
- Fremdformate (.e57/.pcd) zuerst:
  `python tools/pcview/pcview.py convert DATEI --outdir converted`
- Höhen (`z`) bleiben immer in Originalhöhe (z. B. 412.5 m ü. M.), nur X/Y
  werden lokal gemacht.

---

## Warum das hilft

Ein Agent scheitert an komplexen Wolken meist an vier Stellen:
er sieht nichts, er kennt die Gebäudeachse nicht, er schneidet auf einer
willkürlichen Höhe, und er kann Bildpixel nicht in Maße zurückrechnen.
Schritt 1–3 nehmen ihm alle vier Entscheidungen ab.
