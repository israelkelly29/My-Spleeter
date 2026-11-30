#!/usr/bin/env python3
"""
Generador de variantes de reels (alternativa casera a reeep.it).

Toma UN video y produce varias versiones listas para Instagram (1080x1920),
cada una con un cambio distinto para probar cuál funciona mejor:

  - gancho:     mueve un momento fuerte del video al inicio ("cold open")
  - texto:      texto grande en pantalla durante los primeros segundos
  - velocidad:  acelera un poco el video (p. ej. 1.08x)
  - zoom:       encuadre más cerrado (p. ej. 1.10 = 10 % más cerca)
  - duracion:   recorta a un máximo de segundos
  - subtítulos: (opcional, global) quema un archivo .srt en todas las variantes

Uso rápido:
  python3 variantes/variantes.py "Sustituto RI.mp4" --plan variantes/plan_ejemplo.json

Sin --plan genera un juego por defecto de 4 variantes.
Al final escribe resultados.csv para que anotes las estadísticas de cada una.
"""

from __future__ import annotations

import argparse
import os
import platform
import csv
import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ANCHO, ALTO = 1080, 1920
FUENTE_DEFECTO = ("/System/Library/Fonts/Supplemental/Arial Bold.ttf"
                  if platform.system() == "Darwin"
                  else "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")

# En Mac, el ffmpeg normal de Homebrew no trae drawtext/subtitles; ffmpeg-full sí.
_FULL = "/opt/homebrew/opt/ffmpeg-full/bin"
FFMPEG = os.environ.get("FFMPEG_BIN") or (f"{_FULL}/ffmpeg" if os.path.exists(f"{_FULL}/ffmpeg") else "ffmpeg")
FFPROBE = os.environ.get("FFPROBE_BIN") or (f"{_FULL}/ffprobe" if os.path.exists(f"{_FULL}/ffprobe") else "ffprobe")

PLAN_DEFECTO = [
    {"nombre": "A_original"},
    {"nombre": "B_texto", "texto": "Esto cambió todo para mí", "texto_segundos": 3},
    {"nombre": "C_rapido_zoom", "velocidad": 1.08, "zoom": 1.10},
    {"nombre": "D_corto", "duracion": 30},
]


def sondear(video: Path) -> tuple[float, bool]:
    """Devuelve (duración en segundos, ¿tiene audio?)."""
    salida = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=codec_type",
         "-of", "json", str(video)],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(salida.stdout)
    duracion = float(info["format"]["duration"])
    tiene_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    return duracion, tiene_audio


def escapar_ruta_filtro(ruta: Path) -> str:
    """Escapa una ruta para usarla dentro de un filtro de ffmpeg."""
    return str(ruta).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def atempo_cadena(velocidad: float) -> str:
    """atempo solo acepta 0.5–2.0 por filtro; encadena si hace falta."""
    partes, v = [], velocidad
    while v > 2.0:
        partes.append("atempo=2.0")
        v /= 2.0
    while v < 0.5:
        partes.append("atempo=0.5")
        v /= 0.5
    partes.append(f"atempo={v:.4f}")
    return ",".join(partes)


def construir_filtro(var: dict, duracion_src: float, tiene_audio: bool,
                     srt: Path | None, fuente: str, tmp: Path) -> str:
    f = []  # lista de cadenas de filtro

    # 1) Subtítulos sobre el video original (antes de cortar, así los tiempos cuadran)
    base_v = "[0:v]"
    usar_srt = bool(srt and var.get("subtitulos", True))
    filtro_srt = (f"subtitles='{escapar_ruta_filtro(srt)}':"
                  f"force_style='Fontsize=14,Outline=2,MarginV=60'") if usar_srt else ""
    # Por defecto el gancho va SIN subtítulos (para no competir con el texto del gancho)
    srt_en_gancho = usar_srt and var.get("subtitulos_en_gancho", False)
    if usar_srt and (var.get("gancho") is None or srt_en_gancho):
        f.append(f"{base_v}{filtro_srt}[vs]")
        base_v = "[vs]"

    # 2) Gancho: copia un fragmento al inicio y luego el video completo
    gancho = var.get("gancho")
    if gancho is not None:
        g_ini = float(gancho)
        g_dur = float(var.get("gancho_segundos", 3))
        g_fin = min(g_ini + g_dur, duracion_src)
        f.append(f"{base_v}split[v1][v2]")
        f.append(f"[v1]trim={g_ini}:{g_fin},setpts=PTS-STARTPTS[gv]")
        if usar_srt and not srt_en_gancho:
            f.append(f"[v2]{filtro_srt},setpts=PTS-STARTPTS[mv]")
        else:
            f.append("[v2]setpts=PTS-STARTPTS[mv]")
        if tiene_audio:
            f.append("[0:a]asplit[a1][a2]")
            f.append(f"[a1]atrim={g_ini}:{g_fin},asetpts=PTS-STARTPTS[ga]")
            f.append("[a2]asetpts=PTS-STARTPTS[ma]")
            f.append("[gv][ga][mv][ma]concat=n=2:v=1:a=1[vc][ac]")
            v, a = "[vc]", "[ac]"
        else:
            f.append("[gv][mv]concat=n=2:v=1:a=0[vc]")
            v, a = "[vc]", None
    else:
        v, a = base_v, ("[0:a]" if tiene_audio else None)

    # 3) Encuadre vertical 9:16 con zoom opcional
    zoom = float(var.get("zoom", 1.0))
    cadena_v = [
        f"scale={int(ANCHO * zoom)}:{int(ALTO * zoom)}:force_original_aspect_ratio=increase",
        f"crop={ANCHO}:{ALTO}",
        "setsar=1",
    ]

    # 4) Velocidad
    velocidad = float(var.get("velocidad", 1.0))
    if velocidad != 1.0:
        cadena_v.append(f"setpts=PTS/{velocidad}")

    # 5) Texto de gancho en pantalla
    texto = var.get("texto")
    if texto:
        archivo = tmp / f"{var['nombre']}_texto.txt"
        tam = int(var.get("texto_tamano", 78))
        # caracteres por línea aprox. para que quepa en ~85 % del ancho
        ancho_linea = max(8, int(ANCHO * 0.85 / (tam * 0.5)))
        # Si el texto trae "\n", se respetan esos cortes de línea
        lineas = [l for parte in texto.split("\n")
                  for l in (textwrap.wrap(parte, width=ancho_linea) or [""])]
        archivo.write_text("\n".join(lineas), encoding="utf-8")
        seg = float(var.get("texto_segundos", 3))
        y = var.get("texto_y", "h*0.18")
        cadena_v.append(
            f"drawtext=fontfile='{escapar_ruta_filtro(Path(fuente))}':"
            f"textfile='{escapar_ruta_filtro(archivo)}':"
            f"fontsize={tam}:fontcolor=white:line_spacing={tam // 6}:"
            f"box=1:boxcolor=black@0.6:boxborderw={tam // 3}:"
            f"x=(w-text_w)/2:y={y}:"
            f"enable='lte(t,{seg})'"
        )

    f.append(f"{v}{','.join(cadena_v)}[vout]")

    if a:
        cadena_a = [atempo_cadena(velocidad)] if velocidad != 1.0 else ["anull"]
        f.append(f"{a}{','.join(cadena_a)}[aout]")

    return ";".join(f)


def generar(video: Path, plan: list[dict], salida: Path, srt: Path | None,
            fuente: str, calidad: int) -> list[dict]:
    duracion_src, tiene_audio = sondear(video)
    salida.mkdir(parents=True, exist_ok=True)
    filas = []

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        for i, var in enumerate(plan, 1):
            var.setdefault("nombre", f"V{i}")
            destino = salida / f"{video.stem}__{var['nombre']}.mp4"
            filtro = construir_filtro(var, duracion_src, tiene_audio, srt, fuente, tmp)

            cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
                   "-i", str(video), "-filter_complex", filtro, "-map", "[vout]"]
            if tiene_audio:
                cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
            if var.get("duracion"):
                cmd += ["-t", str(var["duracion"])]
            cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(calidad),
                    "-pix_fmt", "yuv420p", "-r", "30", "-movflags", "+faststart",
                    str(destino)]

            print(f"[{i}/{len(plan)}] {var['nombre']} → {destino.name}")
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(f"   ✗ Error:\n{r.stderr}", file=sys.stderr)
                continue
            dur_final, _ = sondear(destino)
            filas.append({
                "variante": var["nombre"],
                "archivo": destino.name,
                "duracion_s": f"{dur_final:.1f}",
                "cambios": describir(var),
                # Columnas para que llenes después de publicar:
                "fecha_publicacion": "", "vistas": "", "me_gusta": "",
                "comentarios": "", "compartidos": "", "guardados": "",
                "retencion_promedio_s": "", "notas": "",
            })
    return filas


def describir(var: dict) -> str:
    partes = []
    if var.get("gancho") is not None:
        partes.append(f"gancho desde {var['gancho']}s ({var.get('gancho_segundos', 3)}s)")
    if var.get("texto"):
        partes.append(f"texto: \"{var['texto']}\"")
    if var.get("subtitulos") is False:
        partes.append("sin subtítulos")
    if float(var.get("velocidad", 1.0)) != 1.0:
        partes.append(f"velocidad {var['velocidad']}x")
    if float(var.get("zoom", 1.0)) != 1.0:
        partes.append(f"zoom {var['zoom']}")
    if var.get("duracion"):
        partes.append(f"máx {var['duracion']}s")
    return "; ".join(partes) or "sin cambios (control)"


def main():
    p = argparse.ArgumentParser(description="Genera variantes de un reel para pruebas A/B.")
    p.add_argument("video", type=Path, help="Video de entrada")
    p.add_argument("--plan", type=Path, help="JSON con la lista de variantes")
    p.add_argument("--srt", type=Path, help="Subtítulos .srt para quemar en todas")
    p.add_argument("--salida", type=Path, help="Carpeta de salida (por defecto: <video>_variantes)")
    p.add_argument("--fuente", default=FUENTE_DEFECTO, help="Archivo .ttf para el texto")
    p.add_argument("--calidad", type=int, default=20, help="CRF de x264 (menor = mejor, 18–23)")
    args = p.parse_args()

    if not shutil.which(FFMPEG):
        sys.exit("Necesitas ffmpeg instalado.")
    if not args.video.exists():
        sys.exit(f"No encuentro el video: {args.video}")

    plan = json.loads(args.plan.read_text(encoding="utf-8")) if args.plan else PLAN_DEFECTO
    salida = args.salida or args.video.with_name(f"{args.video.stem}_variantes")

    filas = generar(args.video, plan, salida, args.srt, args.fuente, args.calidad)
    if filas:
        csv_path = salida / "resultados.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(filas[0].keys()))
            w.writeheader()
            w.writerows(filas)
        print(f"\n✓ {len(filas)} variantes en {salida}\n✓ Hoja para anotar estadísticas: {csv_path}")


if __name__ == "__main__":
    main()
