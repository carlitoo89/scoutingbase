import argparse
import json
import os
import re
import time
from datetime import datetime
import sync_rfaf

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE_DIR, "competiciones.json")
DATA_DIR = os.path.join(BASE_DIR, "data")
ACTAS_DIR = os.path.join(BASE_DIR, "actas")

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(ACTAS_DIR, exist_ok=True)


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


def main():
    parser = argparse.ArgumentParser(description="Sincronizador multi-competición RFAF")
    parser.add_argument("--modo", choices=["offline", "horarios", "actas", "todo"], default="offline")
    parser.add_argument("--comp", help="ID de una competición concreta (opcional)")
    args = parser.parse_args()

    cfg = json.load(open(CFG_PATH, "r", encoding="utf-8"))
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
            # En cuanto la RFAF vuelva a responder, aquí se conectará la descarga online por codCompeticion/codGrupo
            print(f"  [{args.modo}] {c['id']} (codComp={c.get('codCompeticion') or 'pendiente'}, codGrupo={c.get('codGrupo') or 'pendiente'})")
            time.sleep(0.2)

    regenerar_indice(cfg)
    print("Índice data/competiciones.js actualizado.")


if __name__ == "__main__":
    main()
