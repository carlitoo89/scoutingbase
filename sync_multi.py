import argparse
import json
import os
import re
import time
import random
from datetime import datetime
import sync_rfaf

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE_DIR, "competiciones.json")
DATA_DIR = os.path.join(BASE_DIR, "data")
ACTAS_DIR = os.path.join(BASE_DIR, "actas")

# Ajustes muy prudentes para reducir al mínimo el riesgo de bloqueo de IP
PAUSA_JORNADA = 3.0
PAUSA_ACTA_MIN = 4.0
PAUSA_ACTA_MAX = 8.0
MAX_ACTAS_POR_TANDA = 4

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(ACTAS_DIR, exist_ok=True)


def url_jornada_comp(base_url, cod_comp, cod_grupo, cod_temp, j):
    base = (base_url or "https://www.rfaf.es/pnfg/").rstrip("/") + "/"
    return (
        f"{base}NPcd/NFG_CmpJornada?"
        f"cod_primaria=1000120&CodCompeticion={cod_comp}&CodGrupo={cod_grupo}"
        f"&CodTemporada={cod_temp}&CodJornada={j}&CodVista=1"
    )


def cargar_competicion_local(comp_id):
    ruta_js = os.path.join(DATA_DIR, f"{comp_id}.js")
    if not os.path.exists(ruta_js):
        return {"matches": [], "playerPhotos": {}, "jornadasDisponibles": []}
    txt = open(ruta_js, "r", encoding="utf-8").read()
    m = re.search(r"=\s*(\{.*\})\s*;?\s*$", txt, re.S)
    if not m:
        return {"matches": [], "playerPhotos": {}, "jornadasDisponibles": []}
    try:
        return json.loads(m.group(1))
    except Exception:
        return {"matches": [], "playerPhotos": {}, "jornadasDisponibles": []}


def guardar_competicion_local(comp_id, payload):
    payload["actualizado"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    ruta_js = os.path.join(DATA_DIR, f"{comp_id}.js")
    with open(ruta_js, "w", encoding="utf-8") as f:
        f.write("window.RFAF_COMP_DATA = window.RFAF_COMP_DATA || {};\n")
        f.write(f'window.RFAF_COMP_DATA["{comp_id}"] = ' + json.dumps(payload, ensure_ascii=False, indent=2) + ";\n")


def regenerar_indice(cfg):
    ruta_idx = os.path.join(DATA_DIR, "competiciones.js")
    with open(ruta_idx, "w", encoding="utf-8") as f:
        f.write("window.RFAF_CATALOGO = " + json.dumps(cfg, ensure_ascii=False, indent=2) + ";\n")


def procesar_offline(comp):
    comp_id = comp["id"]
    d = cargar_competicion_local(comp_id)
    player_photos = d.get("playerPhotos", {})
    con_jug = 0

    for p in d.get("matches", []):
        p.setdefault("federacion", comp["federacion"])
        p.setdefault("categoria", comp["categoria"])
        p.setdefault("division", comp["division"])
        p.setdefault("grupo", comp["grupo"])
        p.setdefault("compId", comp_id)

        ruta_acta = os.path.join(ACTAS_DIR, f"{p['id']}.html")
        if os.path.exists(ruta_acta) and os.path.getsize(ruta_acta) > 1000:
            html = open(ruta_acta, "r", encoding="utf-8", errors="ignore").read()
            cab = sync_rfaf.extraer_cabecera_de_acta(html)
            if cab.get("home") and cab.get("away"):
                p["home"] = cab["home"]
                p["away"] = cab["away"]
            if cab.get("date"):
                p["date"] = cab["date"]
            if cab.get("time"):
                p["time"] = cab["time"]
            data_acta = sync_rfaf.extraer_jugadores_y_eventos_de_acta(html, player_photos)
            p.update(data_acta)
            if data_acta["homeStarters"] or data_acta["awayStarters"]:
                con_jug += 1

        sc = str(p.get("score", "")).split("-")
        if len(sc) == 2 and (len(sc[0].strip()) > 2 or len(sc[1].strip()) > 2):
            p["score"] = "VS"

    d["totalFotosUnicas"] = len(player_photos)
    d["playerPhotos"] = player_photos
    guardar_competicion_local(comp_id, d)
    print(f"  [offline] {comp_id}: {len(d.get('matches', []))} partidos | {con_jug} actas | {len(player_photos)} fotos")


def procesar_online(comp, cod_temp, modo, max_tanda, partido_id=None):
    comp_id = comp["id"]
    base_url = comp.get("baseUrl", "https://www.rfaf.es/pnfg/")
    dominio = "https://marcadores.rfef.es" if "rfef.es" in base_url else "https://www.rfaf.es"
    cod_comp = comp.get("codCompeticion", "")
    cod_grupo = comp.get("codGrupo", "")
    total_j = int(comp.get("jornadas", 14))

    if not cod_comp or not cod_grupo:
        print(f"  [SKIP] {comp_id}: falta codCompeticion o codGrupo en competiciones.json")
        return

    opener = sync_rfaf.crear_sesion()
    print(f"\n=== {comp_id} ({comp['division']} - {comp['grupo']}) [{dominio}] ===")
    try:
        sync_rfaf.leer_html(opener, base_url)
    except Exception as e:
        print(f"  [ERR] No se pudo conectar con {base_url}: {e}")
        return

    d = cargar_competicion_local(comp_id)
    matches = d.get("matches", [])
    player_photos = d.get("playerPhotos", {})

    # 1. Descargar calendario / horarios si el modo es 'horarios' o 'todo'
    if modo in ("horarios", "todo") and not partido_id:
        nuevos_matches = []
        for j in range(1, total_j + 1):
            print(f"  Jornada {j}/{total_j}...")
            try:
                url_j = url_jornada_comp(base_url, cod_comp, cod_grupo, cod_temp, j)
                html = sync_rfaf.leer_html(opener, url_j)
                ps = sync_rfaf.extraer_partidos(html, j)
                for p in ps:
                    p["id"] = f"{comp_id}-j{j}-{p['codActa']}"
                    p["competicion"] = f"{comp['division']} {comp['categoria']} ({comp['grupo']})"
                    p["federacion"] = comp["federacion"]
                    p["categoria"] = comp["categoria"]
                    p["division"] = comp["division"]
                    p["grupo"] = comp["grupo"]
                    p["compId"] = comp_id
                    if p["actaUrl"].startswith("https://www.rfaf.es") and "rfef.es" in dominio:
                        p["actaUrl"] = p["actaUrl"].replace("https://www.rfaf.es", dominio)
                nuevos_matches.extend(ps)
                print(f"    -> {len(ps)} partidos")
            except Exception as e:
                print(f"    -> Error en Jornada {j}: {e}")
            time.sleep(PAUSA_JORNADA)

        if nuevos_matches:
            matches = nuevos_matches
            d["matches"] = matches
            d["jornadasDisponibles"] = list(range(1, total_j + 1))

    # 2. Descargar actas pendientes (o un partido concreto si se indica --partido)
    if modo in ("actas", "todo") or partido_id:
        nuevas_esta_tanda = 0
        descargadas = 0
        con_jug = 0

        for p in matches:
            if partido_id and p.get("id") != partido_id:
                continue
            if not p.get("actaUrl"):
                continue

            ruta_acta = os.path.join(ACTAS_DIR, f"{p['id']}.html")
            acta_html = ""

            if not partido_id and os.path.exists(ruta_acta) and os.path.getsize(ruta_acta) > 1000:
                acta_html = open(ruta_acta, "r", encoding="utf-8", errors="ignore").read()
                p["actaLocal"] = ruta_acta
                descargadas += 1
            else:
                if not partido_id and nuevas_esta_tanda >= max_tanda:
                    print(f"  [PAUSA TANDA] Límite de {max_tanda} actas nuevas alcanzado en {comp_id}.")
                    break
                try:
                    acta_html = sync_rfaf.leer_html(opener, p["actaUrl"])
                    if len(acta_html) > 1000:
                        with open(ruta_acta, "w", encoding="utf-8") as f:
                            f.write(acta_html)
                        p["actaLocal"] = ruta_acta
                        descargadas += 1
                        nuevas_esta_tanda += 1
                        print(f"    [OK] ({nuevas_esta_tanda}/{max_tanda}) {p['id']} ({p['home']} vs {p['away']})")
                    else:
                        print(f"    [VACIA] {p['id']} — posible límite de IP, deteniendo esta tanda.")
                        break
                except Exception as e:
                    print(f"    [ERR] {p['id']}: {e}")
                if not partido_id:
                    time.sleep(random.uniform(PAUSA_ACTA_MIN, PAUSA_ACTA_MAX))

            if acta_html:
                cab = sync_rfaf.extraer_cabecera_de_acta(acta_html)
                if cab.get("home") and cab.get("away"):
                    p["home"] = cab["home"]
                    p["away"] = cab["away"]
                if cab.get("date"):
                    p["date"] = cab["date"]
                if cab.get("time"):
                    p["time"] = cab["time"]
                data_acta = sync_rfaf.extraer_jugadores_y_eventos_de_acta(acta_html, player_photos)
                p.update(data_acta)
                if data_acta["homeStarters"] or data_acta["awayStarters"]:
                    con_jug += 1

        d["totalActasLocales"] = descargadas
        print(f"  [RESUMEN] {comp_id}: {len(matches)} partidos | {descargadas} actas | {con_jug} con alineación")

    d["totalFotosUnicas"] = len(player_photos)
    d["playerPhotos"] = player_photos
    d["matches"] = matches
    guardar_competicion_local(comp_id, d)


def main():
    parser = argparse.ArgumentParser(description="Sincronizador multi-competición RFAF/RFEF")
    parser.add_argument("--modo", choices=["offline", "horarios", "actas", "todo"], default="offline")
    parser.add_argument("--comp", help="ID de una competición concreta (ej: dhc-unica o dhj-g4)")
    parser.add_argument("--partido", help="ID exacto de un partido para descargar su acta al momento")
    parser.add_argument("--tanda", type=int, default=MAX_ACTAS_POR_TANDA, help="Máximo de actas nuevas por ejecución")
    args = parser.parse_args()

    cfg = json.load(open(CFG_PATH, "r", encoding="utf-8"))
    cod_temp = cfg.get("codTemporada", "22")
    comps = [c for c in cfg.get("competiciones", []) if c.get("activo")]
    if args.comp:
        comps = [c for c in comps if c["id"] == args.comp]

    if not comps:
        print("No hay competiciones activas que coincidan.")
        return

    print(f"Modo: {args.modo} | Competiciones activas: {len(comps)}")
    for c in comps:
        if args.modo == "offline":
            procesar_offline(c)
        else:
            procesar_online(c, cod_temp, args.modo, args.tanda, args.partido)

    regenerar_indice(cfg)
    print("Índice data/competiciones.js actualizado.")


if __name__ == "__main__":
    main()
