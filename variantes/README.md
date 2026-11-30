# Generador de variantes de reels

Alternativa casera a reeep.it: de un video saca varias versiones verticales (1080x1920) para probar cuál funciona mejor en Instagram (por ejemplo con los "reels de prueba").

## Requisitos
- Python 3.10+
- ffmpeg (en Mac: `brew install ffmpeg`)

## Uso
```bash
python3 variantes/variantes.py "Sustituto RI.mp4" --plan variantes/plan_ejemplo.json
# con subtítulos quemados:
python3 variantes/variantes.py "Sustituto RI.mp4" --plan variantes/plan_ejemplo.json --srt subtitulos.srt
```
Crea la carpeta `Sustituto RI_variantes/` con un `.mp4` por variante y `resultados.csv` para anotar vistas, guardados, retención, etc.

## Opciones de cada variante (en el JSON del plan)
| Campo | Qué hace | Ejemplo |
|---|---|---|
| `nombre` | Nombre del archivo | `"B_gancho"` |
| `gancho` | Segundo del video que se copia al inicio | `12` |
| `gancho_segundos` | Duración del fragmento de gancho | `3` |
| `texto` | Texto grande arriba en pantalla | `"Jesús fue tu sustituto"` |
| `texto_segundos` | Cuánto dura el texto | `3` |
| `velocidad` | Acelera o frena | `1.08` |
| `zoom` | Encuadre más cerrado | `1.10` |
| `duracion` | Recorta a máximo N segundos | `30` |
| `texto_tamano` | Tamaño del texto en px (defecto 78) | `130` |
| `texto_y` | Posición vertical (expresión ffmpeg) | `"h*0.15"` |
| `subtitulos_en_gancho` | `true` = también subtítulos durante el gancho | `false` |
| `subtitulos` | `false` = esta variante sin el .srt de `--srt` | `false` |

Consejo: cambia **una sola cosa por variante** respecto al control, así sabes qué causó la diferencia.
