# pcview – Punktwolken für Agenten sichtbar machen

`pcview` rendert aus großen Punktwolken **Grundrisse**, **Schnitte** und **Übersichts­blätter**
als PNG – und schreibt zu **jedem** Bild eine JSON-Datei mit dem exakten
Pixel↔Welt-Transform. Damit kann ein Agent (Claude, GPT, …) die Wolke nicht nur
*sehen*, sondern das Gesehene auch in echte Koordinaten zurückrechnen.

Genau das war das Problem: Ein Agent, der nur Zahlenkolonnen bekommt, kann bei
komplexen Punktwolken keine sauberen Grundrisse und Schnitte erzeugen.

## Was es löst

| Problem beim Agenten | Lösung in pcview |
|---|---|
| Wolke zu groß für RAM/Kontext | alles wird **gestreamt** (chunked), nichts wird komplett geladen |
| Gebäude ist verdreht → Schnitte laufen schräg durch Wände | `--auto-rotate` findet die Gebäudeachse (Minimalflächen-Box) und richtet alles aus |
| Koordinaten wie 2657396.09 / 1245599.99 unlesbar | **lokales Koordinatensystem** ab der Gebäudeecke (0,0); Rücktransformation steht im JSON |
| „Auf welcher Höhe schneiden?" | Höhenhistogramm → Geschosse werden erkannt, Schnitthöhe (Boden + 1,20 m) vorgeschlagen |
| Draufsicht ist nur graue Suppe (Boden + Decke) | es wird eine **Scheibe** (Slab) geschnitten, nicht die ganze Wolke projiziert |
| Rauschen im Bild | `--mode binary --min-pts 3` → CAD-reife Schwarz-Weiß-Linien |
| Agent sieht ein Bild, kennt aber keine Maße | JSON-Sidecar mit Auflösung, Ausdehnung und Pixel→Welt-Formel |

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Abhängigkeiten: `numpy`, `matplotlib`, `laspy[lazrs]`, `plyfile`.
**Kein CloudComPy nötig**, keine Kompilierung, läuft headless (ohne Grafikkarte/X-Server).

Formate direkt lesbar: `.las .laz .ply .xyz .txt .csv .pts .asc`
Alles andere (`.e57`, `.pcd`, `.bin`, …) über die vorhandene CloudCompare-Installation:

```bash
python pcview.py convert scan.e57 --outdir converted    # nutzt CloudCompare-CLI
```

## Arbeitsablauf (genau diese Reihenfolge für Agenten)

```bash
# 1. Erst verstehen: Größe, Einheiten, Drehwinkel, Geschosse, Schnitthöhen
python pcview.py info wolke.laz --auto-rotate

# 2. Ein Blatt zum Anschauen: Grundriss + 2 Ansichten + Höhenhistogramm
python pcview.py overview wolke.laz -o out/overview.png --auto-rotate

# 3. Grundriss pro Geschoss (Schnitthöhe wird automatisch gewählt)
python pcview.py plan wolke.laz -o out/eg.png  --auto-rotate --level 0
python pcview.py plan wolke.laz -o out/og.png  --auto-rotate --level 1

# 4. Sauberer Strich-Grundriss ohne Rauschen (zum Nachzeichnen/Vektorisieren)
python pcview.py plan wolke.laz -o out/eg_clean.png --auto-rotate --level 0 \
       --mode binary --min-pts 3 --raw

# 5. Schnitte – im LOKALEN, ausgerichteten System
python pcview.py section wolke.laz -o out/schnitt_a.png --auto-rotate --axis y --at 5.0
python pcview.py section wolke.laz -o out/schnitt_b.png --auto-rotate \
       --line 0 0 14 10 --thick 0.3         # beliebige Schnittlinie

# 6. Unklare Geschossaufteilung? Scheibenstapel ansehen
python pcview.py slices wolke.laz -o out/slices.png --auto-rotate --n 8
```

Wichtig: `--auto-rotate` bei **allen** Aufrufen derselben Wolke verwenden –
dann liegen Grundriss und Schnitt garantiert im selben Koordinatensystem, eine
Wand bei `x = 5.0` im Grundriss ist auch im Schnitt bei `5.0`.

## Die JSON-Datei neben jedem Bild

```json
{
  "command": "plan",
  "slab_z": [413.61, 413.81],
  "frame": {
    "rotation_deg": 23.0,
    "rotation_centre_world": [2657404.4917, 1245607.3342],
    "local_origin_offset": [2657397.4, 1245602.3],
    "local_origin_in_world": [2657399.9308, 1245599.9292]
  },
  "raster": {
    "width_px": 702, "height_px": 502,
    "resolution_m_per_px": 0.02,
    "extent_world": {"umin": 0.07, "umax": 14.11, "vmin": 0.02, "vmax": 10.06},
    "pixel_to_world": "u = umin + (col + 0.5) * res ; v = vmin + (row + 0.5) * res"
  }
}
```

Damit kann der Agent aus einem Bildpixel eine Koordinate machen, Wandachsen
bemaßen und am Ende z. B. eine DXF/SVG-Linienzeichnung schreiben.

## Wichtigste Optionen

| Option | Wirkung |
|---|---|
| `--res 0.02` | Rasterauflösung in m/Pixel (0.01–0.05 sinnvoll; kleiner = schärfer = langsamer) |
| `--stride 10` | nur jeden 10. Punkt lesen – schnelle Vorschau bei riesigen Wolken |
| `--mode density\|binary\|height` | Dichte (Standard), Schwarz-Weiß, oder Höhe farbcodiert (Gelände/Dach) |
| `--min-pts 3` | in `binary`: Zelle erst ab 3 Punkten schwarz → filtert Rauschen |
| `--thick 0.2` | Dicke der geschnittenen Scheibe in m |
| `--zmin/--zmax`, `--at` | Schnitthöhe manuell statt automatisch |
| `--bbox XMIN YMIN XMAX YMAX` | Ausschnitt/Zoom (lokale Koordinaten) – z. B. ein einzelner Raum |
| `--raw` | zusätzlich `<name>.raw.png`: nacktes Raster, 1 Pixel = 1 Zelle, ohne Achsen |
| `--world-coords` | Achsen in Original-Weltkoordinaten statt lokal |

## Größenordnung

Alle Operationen laufen in zwei Streaming-Durchläufen; der Speicherbedarf hängt
nur von der Rastergröße ab, nicht von der Punktzahl. 100 Mio. Punkte sind
unkritisch; für schnelle Vorschauen `--stride 20` setzen.

## Und CloudComPy?

Für diesen Zweck wird es **nicht** gebraucht – Slicen und Rastern macht pcview
selbst, ohne Kompilieren und ohne GUI. CloudComPy lohnt sich, wenn du echte
CloudCompare-Algorithmen brauchst (ICP-Registrierung, M3C2, Poisson-Mesh,
Cloud-zu-Mesh-Distanzen). Installation dann lokal:

1. Binary laden: https://www.simulation.openfields.fr/index.php/cloudcompy-downloads
   (aktuelle Builds brauchen nur Python 3.12, kein Conda mehr)
2. `python3.12 -m venv ~/.venv312 && source ~/.venv312/bin/activate`
3. `pip install numpy scipy requests psutil matplotlib numpy-quaternion cmake`
4. Archiv entpacken, dann `cd CloudComPy312 && source bin/envCloudComPy.sh activate`
5. Test: `python -c "import cloudComPy as cc; print(cc.GetVersion())"`

Doku: https://github.com/CloudCompare/CloudComPy
