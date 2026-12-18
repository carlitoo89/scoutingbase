import json
import os
import re
import time
import urllib.request
import urllib.parse
import http.cookiejar
from datetime import datetime
from html import unescape

# Configuración
BASE_URL = "https://www.rfaf.es/pnfg/"
HOME_URL = BASE_URL
COMPETICION = "48466083"
GRUPO = "48466084"
TEMPORADA = "22"
COMPETICION_NOMBRE = "División de Honor Cadete"

JORNADA_DESDE = 1
JORNADA_HASTA = 14
PAUSA_JORNADA = 1.0
PAUSA_ACTA = 1.5
ACTAS_DIR = "actas"

def url_jornada(j):
    return (
        f"https://www.rfaf.es/pnfg/NPcd/NFG_CmpJornada?"
        f"cod_primaria=1000120&CodCompeticion={COMPETICION}&CodGrupo={GRUPO}"
        f"&CodTemporada={TEMPORADA}&CodJornada={j}&CodVista=1"
    )

def crear_sesion():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = [
        ("User-Agent", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Safari/605.1.15"),
        ("Accept-Language", "es-ES,es;q=0.9"),
    ]
    return opener

def leer_html(opener, url):
    req = urllib.request.Request(url)
    with opener.open(req, timeout=20) as resp:
        raw = resp.read()
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1", errors="ignore")

def limpiar_texto(s):
    if not s:
        return ""
    s = re.sub(r"<[^>]+>", " ", s)
    s = unescape(s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def norm_name(s):
    return re.sub(r"\s+", " ", (s or "").strip().upper())

def extraer_partidos(html, j):
    partidos = []
    vistos = set()

    # Ancla exacta: cada partido tiene un enlace NFG_CmpPartido con su CodActa
    matches_acta = list(re.finditer(r'href="([^"]*NFG_CmpPartido[^"]*)"', html, re.I))
    if not matches_acta:
        return partidos

    for idx, m in enumerate(matches_acta):
        href = unescape(m.group(1))
        acta_url = "https://www.rfaf.es" + href if href.startswith("/") else (
            href if href.startswith("http") else "https://www.rfaf.es/pnfg/NPcd/" + href
        )
        # Ventana de contexto del bloque del partido (antes y después del enlace)
        prev_end = matches_acta[idx - 1].end() if idx > 0 else max(0, m.start() - 3500)
        start = max(prev_end, m.start() - 3500)
        end = min(len(html), m.end() + 400)
        b = html[start:end]

        equipos = [limpiar_texto(x) for x in re.findall(r'<a[^>]*href="[^"]*NFG_VisEquipos[^"]*"[^>]*>(.*?)</a>', b, re.S | re.I)]
        equipos = [e for e in equipos if e]
        if len(equipos) < 2:
            equipos = [limpiar_texto(x) for x in re.findall(r'<span[^>]*class="[^"]*nombre_equipo[^"]*"[^>]*>(.*?)</span>', b, re.S | re.I)]
            equipos = [e for e in equipos if e]
        if len(equipos) >= 2:
            home, away = equipos[-2], equipos[-1]
        else:
            home, away = f"Local {idx+1}", f"Visitante {idx+1}"

        escudos = re.findall(r'<img[^>]*src="([^"]*escudo[^"]*)"', b, re.I)
        home_crest = escudos[-2] if len(escudos) >= 2 else (escudos[-1] if len(escudos) == 1 else "")
        away_crest = escudos[-1] if len(escudos) >= 2 else ""

        nums = re.findall(r'<span[^>]*wid2_resultado[^>]*>(.*?)</span>', b, re.S | re.I)
        if len(nums) >= 2:
            g1 = re.sub(r"\D", "", limpiar_texto(nums[-2]))
            g2 = re.sub(r"\D", "", limpiar_texto(nums[-1]))
            score = f"{g1} - {g2}" if (g1 != "" and g2 != "" and len(g1) <= 2 and len(g2) <= 2) else "VS"
        else:
            score = "VS"

        texto_b = limpiar_texto(b)
        fecha_m = re.search(r'(\d{2}-\d{2}-\d{4}|\d{2}/\d{2}/\d{4})', texto_b)
        hora_m = re.search(r'(\d{2}:\d{2})', texto_b)
        fecha = fecha_m.group(1) if fecha_m else "Por confirmar"
        hora = hora_m.group(1) if hora_m else ""

        cod_acta_m = re.search(r'CodActa=(\d+)', href, re.I)
        cod_acta = cod_acta_m.group(1) if cod_acta_m else f"{j}-{idx+1}"
        if cod_acta in vistos:
            continue
        vistos.add(cod_acta)

        pid = f"dhc-j{j}-{len(partidos)+1:02d}"
        partidos.append({
            "id": pid,
            "codActa": cod_acta,
            "competicion": COMPETICION_NOMBRE,
            "jornada": f"Jornada {j}",
            "jornadaNum": j,
            "date": fecha,
            "time": hora,
            "home": home,
            "away": away,
            "homeCrest": home_crest,
            "awayCrest": away_crest,
            "score": score,
            "actaUrl": acta_url,
            "actaLocal": "",
            "homeStarters": [],
            "homeBench": [],
            "awayStarters": [],
            "awayBench": [],
            "events": {},
        })
    return partidos


def extraer_cabecera_de_acta(html):
    info = {}
    mf = re.search(r"Ficha de Partido.{0,2000}", html, re.S | re.I)
    if not mf:
        return info
    txt = re.sub(r"<script.*?</script>|<style.*?</style>", " ", mf.group(0), flags=re.S | re.I)
    txt = limpiar_texto(txt)

    fm = re.search(r"(\d{2}-\d{2}-\d{4})", txt)
    hm = re.search(r"(\d{2}:\d{2})\s*h", txt, re.I)
    if fm:
        info["date"] = fm.group(1)
    if hm:
        info["time"] = hm.group(1)

    # Extraer los 2 nombres de equipo entre "(Grupo Único)" y el primer <img>/escudo
    m_eq = re.search(r"Grupo\s+Único\)\s*(.*?)(?:<img|Escudo|$)", mf.group(0), re.S | re.I)
    if m_eq:
        raw_eq = re.sub(r"<script.*?</script>|<style.*?</style>", " ", m_eq.group(1), flags=re.S | re.I)
        # Separar por etiquetas HTML para no pegar los dos nombres
        partes = [limpiar_texto(x) for x in re.split(r"<[^>]+>", raw_eq)]
        partes = [p for p in partes if len(p) > 2]
        if len(partes) >= 2:
            info["home"] = partes[0]
            info["away"] = partes[1]
    return info

def extraer_jugadores_y_eventos_de_acta(html, player_photos):
    res = {
        "homeStarters": [],
        "homeBench": [],
        "awayStarters": [],
        "awayBench": [],
        "events": {},
    }

    # Extraer secciones Titulares / Suplentes en orden (local titulares, local suplentes, visitante titulares, visitante suplentes)
    bloques = re.split(r'(Titulares\s*</strong>\s*</h5>|Suplentes\s*</strong>\s*</h5>)', html, flags=re.I)
    listas_tit = []
    listas_sup = []

    for i in range(1, len(bloques) - 1, 2):
        etiqueta = bloques[i].lower()
        contenido = bloques[i + 1]
        # Cortar si empieza la sección Tarjetas u otra grande
        contenido = re.split(r'<h4>\s*Tarjetas\s*</h4>', contenido, flags=re.I)[0]

        filas = re.findall(r'<tr[^>]*jugador=(\d+)[^>]*>(.*?)</tr>', contenido, re.S | re.I)
        jugadores = []
        for raw_id, fila_html in filas:
            pid = f"rfaf_{raw_id}"
            celdas = re.findall(r'<td[^>]*>(.*?)</td>', fila_html, re.S | re.I)
            if len(celdas) < 3:
                continue
            dorsal = limpiar_texto(celdas[0])
            nombre = limpiar_texto(celdas[2])
            img_m = re.search(r'src="(data:image/[^"]+)"', celdas[1], re.I)
            if img_m and pid not in player_photos:
                player_photos[pid] = img_m.group(1)

            if nombre:
                jugadores.append({
                    "playerId": pid,
                    "number": dorsal,
                    "name": nombre,
                })
        if "titulares" in etiqueta:
            listas_tit.append(jugadores)
        elif "suplentes" in etiqueta:
            listas_sup.append(jugadores)

    if len(listas_tit) >= 1: res["homeStarters"] = listas_tit[0]
    if len(listas_tit) >= 2: res["awayStarters"] = listas_tit[1]
    if len(listas_sup) >= 1: res["homeBench"] = listas_sup[0]
    if len(listas_sup) >= 2: res["awayBench"] = listas_sup[1]

    # Mapa temporal SOLO de este acta (nombre normalizado -> playerId) para asignar goles y tarjetas
    home_map = {}
    away_map = {}
    all_map = {}
    for j in res["homeStarters"] + res["homeBench"]:
        home_map[norm_name(j["name"])] = j["playerId"]
        all_map[norm_name(j["name"])] = j["playerId"]
    for j in res["awayStarters"] + res["awayBench"]:
        away_map[norm_name(j["name"])] = j["playerId"]
        all_map[norm_name(j["name"])] = j["playerId"]

    def ensure_ev(pid):
        if pid not in res["events"]:
            res["events"][pid] = {"goals": 0, "yellow": 0, "red": 0, "goalMins": [], "cardMins": []}
        return res["events"][pid]

    # GOLES
    mg = re.search(r'>Goles</div>.*?<table[^>]*>(.*?)</table>', html, re.S | re.I)
    if mg:
        for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', mg.group(1), re.S | re.I):
            tds = re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S | re.I)
            if len(tds) < 2:
                continue
            txt_j = limpiar_texto(tds[1])
            min_m = re.search(r'\((\d+\+?[\d]*)\'?\)', txt_j)
            minuto = min_m.group(1) if min_m else ""
            nombre_limpio = norm_name(re.sub(r'\([^)]*\)', '', txt_j))
            pid = all_map.get(nombre_limpio)
            if pid:
                ev = ensure_ev(pid)
                ev["goals"] += 1
                if minuto:
                    ev["goalMins"].append(minuto)

    # TARJETAS (tabla 1 = local, tabla 2 = visitante)
    tablas_tarj = re.findall(r'<h4>\s*Tarjetas\s*</h4>.*?<table[^>]*>(.*?)</table>', html, re.S | re.I)
    for idx, t_html in enumerate(tablas_tarj[:2]):
        team_map = home_map if idx == 0 else away_map
        for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', t_html, re.S | re.I):
            tds = re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S | re.I)
            if len(tds) < 2:
                continue
            icono = tds[0].lower()
            txt_j = limpiar_texto(tds[1])
            min_m = re.search(r'\((\d+\+?[\d]*)\'?\)', txt_j)
            minuto = min_m.group(1) if min_m else ""
            nombre_limpio = norm_name(re.sub(r'\([^)]*\)', '', txt_j))
            pid = team_map.get(nombre_limpio) or all_map.get(nombre_limpio)
            if pid:
                ev = ensure_ev(pid)
                if "roja" in icono or "expul" in icono:
                    ev["red"] += 1
                    if minuto: ev["cardMins"].append(f"R{minuto}'")
                elif "doble" in icono or "2a" in icono:
                    ev["yellow"] += 1
                    ev["red"] += 1
                    if minuto: ev["cardMins"].append(f"2A{minuto}'")
                else:
                    ev["yellow"] += 1
                    if minuto: ev["cardMins"].append(f"A{minuto}'")

    return res

def main():
    os.makedirs(ACTAS_DIR, exist_ok=True)
    opener = crear_sesion()
    print("1. Aceptando cookie inicial en RFAF...")
    try:
        leer_html(opener, HOME_URL)
    except Exception as e:
        print(f"ERROR al conectar con la RFAF: {e}")
        return

    todos = []
    for j in range(JORNADA_DESDE, JORNADA_HASTA + 1):
        print(f"2. Descargando Jornada {j}/{JORNADA_HASTA}...")
        try:
            html = leer_html(opener, url_jornada(j))
            ps = extraer_partidos(html, j)
            todos.extend(ps)
            print(f"   -> {len(ps)} partidos")
        except Exception as e:
            print(f"   -> Error en Jornada {j}: {e}")
        time.sleep(PAUSA_JORNADA)

    if not todos:
        print("\nAVISO: La RFAF no devolvió partidos.")
        print("No se ha sobrescrito data.js.")
        return

    print(f"\n3. Leyendo/descargando actas ({len(todos)} partidos)...")
    descargadas = 0
    con_jugadores = 0
    player_photos = {}

    for p in todos:
        if not p["actaUrl"]:
            continue
        ruta = os.path.join(ACTAS_DIR, f"{p['id']}.html")
        acta_html = ""
        if os.path.exists(ruta) and os.path.getsize(ruta) > 1000:
            with open(ruta, "r", encoding="utf-8", errors="ignore") as f:
                acta_html = f.read()
            p["actaLocal"] = ruta
            descargadas += 1
        else:
            try:
                acta_html = leer_html(opener, p["actaUrl"])
                if len(acta_html) > 1000:
                    with open(ruta, "w", encoding="utf-8") as f:
                        f.write(acta_html)
                    p["actaLocal"] = ruta
                    descargadas += 1
                    print(f"   [OK] {p['id']} ({p['home']} vs {p['away']})")
                else:
                    print(f"   [VACIA] {p['id']} (se reintentará en la próxima ejecución)")
            except Exception as e:
                print(f"   [ERR] {p['id']}: {e}")
            time.sleep(PAUSA_ACTA)

        if acta_html:
            cab = extraer_cabecera_de_acta(acta_html)
            if cab.get("home") and cab.get("away"):
                p["home"] = cab["home"]
                p["away"] = cab["away"]
            if cab.get("date"):
                p["date"] = cab["date"]
            if cab.get("time"):
                p["time"] = cab["time"]
            data_acta = extraer_jugadores_y_eventos_de_acta(acta_html, player_photos)
            p.update(data_acta)
            if data_acta["homeStarters"] or data_acta["awayStarters"]:
                con_jugadores += 1

    salida = {
        "actualizado": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "competicion": COMPETICION_NOMBRE,
        "jornada": JORNADA_HASTA,
        "jornadasDisponibles": list(range(JORNADA_DESDE, JORNADA_HASTA + 1)),
        "totalActasLocales": descargadas,
        "totalFotosUnicas": len(player_photos),
        "playerPhotos": player_photos,
        "matches": todos,
    }

    with open("rfaf_liga_completa.json", "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=2)

    with open("data.js", "w", encoding="utf-8") as f:
        f.write("window.RFAF_DATA = " + json.dumps(salida, ensure_ascii=False, indent=2) + ";\n")

    print(f"\nListo! {len(todos)} partidos | {descargadas} actas | {con_jugadores} con alineaciones | {len(player_photos)} fotos únicas guardadas.")

if __name__ == "__main__":
    main()
