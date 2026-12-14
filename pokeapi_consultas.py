#!/usr/bin/env python3
"""Consultas a la PokeAPI (https://pokeapi.co) con requests.

Uso:
    python pokeapi_consultas.py                      # responde todas las preguntas
    python pokeapi_consultas.py --preguntas 1a,2a    # solo algunas
    python pokeapi_consultas.py --inicial squirtle   # otro Pokémon inicial para 2a

Las respuestas se guardan en caché (carpeta .cache_pokeapi), así que la
segunda ejecución es casi instantánea y no vuelve a golpear la API.

Supuestos (unidades de la API):
  - altura en decímetros (10 = 1 m); peso en hectogramos (10 = 1 kg).
  - "Región de Kanto/Johto" = Pokémon introducidos en la generación 1/2
    (Kanto: #1-151, Johto: #152-251).
  - Solo se consideran formas base (id < 10000), salvo en la pregunta 4b,
    donde se revisan también las formas alternativas ("toda la API").
"""
import argparse
import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

try:
    from tqdm import tqdm
except ImportError:  # tqdm es opcional
    tqdm = None

BASE = "https://pokeapi.co/api/v2"
CACHE_DIR = Path(".cache_pokeapi")
ID_MAX_BASE = 10000  # ids >= 10000 son formas alternativas (mega, regionales...)
HILOS = 12

# ---------------------------------------------------------------- red / caché
SESION = requests.Session()
SESION.headers["User-Agent"] = "pokeapi-tarea-clase/1.0"
_reintentos = Retry(total=4, backoff_factor=1,
                    status_forcelist=(429, 500, 502, 503, 504),
                    allowed_methods=("GET",))
SESION.mount("https://", HTTPAdapter(max_retries=_reintentos, pool_maxsize=HILOS))


def get_json(url):
    """GET con caché en disco. Devuelve dict o None si falla (nunca lanza)."""
    if not url.startswith("http"):
        url = f"{BASE}/{url.lstrip('/')}"
    archivo = CACHE_DIR / (hashlib.sha1(url.encode()).hexdigest() + ".json")
    if archivo.exists():
        try:
            return json.loads(archivo.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass  # caché corrupta: se vuelve a descargar
    try:
        r = SESION.get(url, timeout=15)
        r.raise_for_status()
        datos = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"  [aviso] no se pudo obtener {url}: {e}", file=sys.stderr)
        return None
    CACHE_DIR.mkdir(exist_ok=True)
    archivo.write_text(json.dumps(datos), encoding="utf-8")
    return datos


def listar_todo(ruta, limite=500):
    """Recorre un endpoint de lista siguiendo la paginación ('next')."""
    url, resultados = f"{BASE}/{ruta}?limit={limite}", []
    while url:
        pagina = get_json(url)
        if not pagina:
            break
        resultados.extend(pagina.get("results", []))
        url = pagina.get("next")
    return resultados


def descargar_muchos(urls, desc="Descargando"):
    """Descarga varias URLs en paralelo. Devuelve {url: datos} sin los fallos."""
    urls = list(dict.fromkeys(urls))
    salida = {}
    with ThreadPoolExecutor(max_workers=HILOS) as ex:
        futuros = {ex.submit(get_json, u): u for u in urls}
        it = as_completed(futuros)
        if tqdm:
            it = tqdm(it, total=len(futuros), desc=desc)
        for f in it:
            datos = f.result()
            if datos:
                salida[futuros[f]] = datos
    return salida


# ------------------------------------------------------------------ utilidades
def id_de_url(url):
    return int(url.rstrip("/").split("/")[-1])


def pokemon_de_tipo(tipo, solo_base=True):
    """[(id, nombre)] de un tipo, ordenado por id."""
    datos = get_json(f"type/{tipo}")
    if not datos:
        return []
    resultado = []
    for entrada in datos.get("pokemon", []):
        p = entrada.get("pokemon") or {}
        if not p.get("url"):
            continue
        pid = id_de_url(p["url"])
        if solo_base and pid >= ID_MAX_BASE:
            continue
        resultado.append((pid, p["name"]))
    return sorted(set(resultado))


def ids_de_generacion(numero):
    datos = get_json(f"generation/{numero}")
    if not datos:
        return set()
    return {id_de_url(s["url"]) for s in datos.get("pokemon_species", [])}


def stat_base(pokemon, nombre):
    for s in pokemon.get("stats") or []:
        if (s.get("stat") or {}).get("name") == nombre:
            return s.get("base_stat")
    return None


def cargar_pokemon(ids):
    """{id: datos} de /pokemon/<id> (descarga en paralelo)."""
    urls = {f"{BASE}/pokemon/{i}": i for i in ids}
    datos = descargar_muchos(urls, "Pokémon")
    return {urls[u]: d for u, d in datos.items()}


def titulo(texto):
    print("\n" + "=" * 70 + f"\n{texto}\n" + "=" * 70)


# ------------------------------------------------------------------ preguntas
def p1a():
    titulo("1a) ¿Cuántos Pokémon de tipo fuego hay en Kanto?")
    kanto = ids_de_generacion(1)
    # Para formas base, id del Pokémon == id de la especie.
    fuego = [(i, n) for i, n in pokemon_de_tipo("fire") if i in kanto]
    print(f"Respuesta: {len(fuego)} Pokémon de tipo fuego en Kanto (gen. 1)")
    print(", ".join(f"#{i} {n}" for i, n in fuego))


def p1b():
    titulo("1b) Pokémon tipo agua con altura > 10 (más de 1 m)")
    agua = pokemon_de_tipo("water")
    datos = cargar_pokemon([i for i, _ in agua])
    altos = sorted(
        ((d.get("height"), d["name"]) for d in datos.values()
         if (d.get("height") or 0) > 10),
        reverse=True,
    )
    print(f"Respuesta: {len(altos)} Pokémon de {len(datos)} analizados")
    for altura, nombre in altos:
        print(f"  {nombre:<22} altura={altura} ({altura / 10:.1f} m)")


def describir_condicion(detalles):
    """Convierte evolution_details en texto legible ('nivel 16', 'objeto fire-stone'...)."""
    nombres = {"min_level": "nivel", "item": "objeto", "min_happiness": "felicidad",
               "time_of_day": "hora", "held_item": "con objeto", "known_move": "conoce",
               "location": "lugar", "min_beauty": "belleza", "min_affection": "afecto"}
    textos = []
    for d in detalles or []:
        partes = []
        for clave, valor in d.items():
            if clave == "trigger" or valor in (None, "", False):
                continue
            if isinstance(valor, dict):
                valor = valor.get("name", "?")
            partes.append(f"{nombres.get(clave, clave)} {valor}")
        trigger = (d.get("trigger") or {}).get("name", "")
        textos.append(", ".join(partes) or trigger)
    return " / ".join(dict.fromkeys(t for t in textos if t))


def imprimir_cadena(nodo, prefijo="", raiz=True):
    if raiz:
        print(nodo["species"]["name"])
    hijos = nodo.get("evolves_to") or []
    for i, hijo in enumerate(hijos):
        ultimo = i == len(hijos) - 1
        cond = describir_condicion(hijo.get("evolution_details"))
        print(f"{prefijo}{'└─ ' if ultimo else '├─ '}{hijo['species']['name']}"
              + (f"  ({cond})" if cond else ""))
        imprimir_cadena(hijo, prefijo + ("   " if ultimo else "│  "), raiz=False)


def p2a(inicial):
    titulo(f"2a) Cadena evolutiva completa de {inicial}")
    especie = get_json(f"pokemon-species/{inicial.lower()}")
    if not especie:
        print(f"No se encontró el Pokémon '{inicial}'.")
        return
    url_cadena = (especie.get("evolution_chain") or {}).get("url")
    cadena = get_json(url_cadena) if url_cadena else None
    if not cadena:
        print("No hay información de cadena evolutiva disponible.")
        return
    imprimir_cadena(cadena["chain"])


def sin_evoluciones(ids_especie):
    """Especies que no evolucionan ni vienen de otra (cadena de una sola etapa)."""
    especies = descargar_muchos([f"{BASE}/pokemon-species/{i}" for i in ids_especie],
                                "Especies")
    candidatas = {u: d for u, d in especies.items() if not d.get("evolves_from_species")}
    urls_cadena = {u: (d.get("evolution_chain") or {}).get("url") for u, d in candidatas.items()}
    cadenas = descargar_muchos([c for c in urls_cadena.values() if c], "Cadenas")
    resultado = []
    for u, d in candidatas.items():
        cadena = cadenas.get(urls_cadena[u])
        if cadena is None:
            continue  # dato incompleto: no se afirma nada
        if not cadena["chain"].get("evolves_to"):
            resultado.append(d["name"])
    return sorted(resultado)


def p2b():
    titulo("2b) Pokémon eléctricos sin evoluciones (ni preevolución)")
    electricos = pokemon_de_tipo("electric")
    sin = sin_evoluciones([i for i, _ in electricos])
    print(f"Respuesta: {len(sin)} de {len(electricos)} Pokémon eléctricos")
    print(", ".join(sin))


def p3a():
    titulo("3a) Mayor ataque base en Johto (gen. 2)")
    datos = cargar_pokemon(sorted(ids_de_generacion(2)))
    ranking = sorted(((stat_base(d, "attack") or 0, d["name"]) for d in datos.values()),
                     reverse=True)
    mejor = ranking[0][0]
    ganadores = [n for a, n in ranking if a == mejor]
    print(f"Respuesta: {', '.join(ganadores)} con ataque base {mejor}")
    print("Top 5:", ", ".join(f"{n} ({a})" for a, n in ranking[:5]))


_TODOS = None


def todos_los_pokemon():
    """Todos los Pokémon de la API, incluidas formas (se descarga una sola vez)."""
    global _TODOS
    if _TODOS is None:
        ids = [id_de_url(p["url"]) for p in listar_todo("pokemon")]
        _TODOS = cargar_pokemon(ids)
    return _TODOS


def p3b():
    titulo("3b) Mayor velocidad base entre los NO legendarios")
    base = [d for i, d in todos_los_pokemon().items() if i < ID_MAX_BASE]
    por_velocidad = sorted(base, key=lambda d: stat_base(d, "speed") or 0, reverse=True)
    # Solo se consulta la especie de los más rápidos (no hace falta revisar las 1000+).
    candidatos = por_velocidad[:80]
    especies = descargar_muchos([d["species"]["url"] for d in candidatos], "Especies")
    validos = []
    for d in candidatos:
        esp = especies.get(d["species"]["url"])
        if esp is None:
            continue
        if esp.get("is_legendary") or esp.get("is_mythical"):
            continue
        validos.append((stat_base(d, "speed"), d["name"]))
    if not validos:
        print("No se pudo determinar (faltan datos de especies).")
        return
    mejor = validos[0][0]
    print(f"Respuesta: {', '.join(n for v, n in validos if v == mejor)} con velocidad base {mejor}")
    print("Top 5 no legendarios:", ", ".join(f"{n} ({v})" for v, n in validos[:5]))
    print("(se excluyen también los míticos)")


def p4a():
    titulo("4a) Hábitat más común entre los Pokémon tipo planta")
    plantas = pokemon_de_tipo("grass")
    especies = descargar_muchos([f"{BASE}/pokemon-species/{i}" for i, _ in plantas], "Especies")
    habitats = Counter()
    sin_dato = 0
    for d in especies.values():
        h = (d.get("habitat") or {}).get("name")
        if h:
            habitats[h] += 1
        else:
            sin_dato += 1
    if not habitats:
        print("No hay datos de hábitat disponibles.")
        return
    top, cantidad = habitats.most_common(1)[0]
    print(f"Respuesta: '{top}' con {cantidad} Pokémon")
    print("Distribución:", dict(habitats.most_common()))
    print(f"({sin_dato} Pokémon planta no tienen hábitat registrado en la API)")


def p4b():
    titulo("4b) Pokémon con el menor peso registrado")
    pesos = [(d["weight"], d["name"]) for d in todos_los_pokemon().values()
             if (d.get("weight") or 0) > 0]  # peso 0/nulo = dato incompleto
    if not pesos:
        print("No hay datos de peso.")
        return
    minimo = min(p for p, _ in pesos)
    ganadores = sorted(n for p, n in pesos if p == minimo)
    print(f"Respuesta: peso {minimo} hg ({minimo / 10} kg) -> {', '.join(ganadores)}")


# ------------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="Consultas a la PokeAPI")
    ap.add_argument("--inicial", default="charmander", help="Pokémon para la pregunta 2a")
    ap.add_argument("--preguntas", default="all",
                    help="lista separada por comas, p. ej. 1a,2b (por defecto: todas)")
    args = ap.parse_args()

    todas = {"1a": p1a, "1b": p1b, "2a": lambda: p2a(args.inicial), "2b": p2b,
             "3a": p3a, "3b": p3b, "4a": p4a, "4b": p4b}
    elegidas = list(todas) if args.preguntas == "all" else [
        p.strip().lower() for p in args.preguntas.split(",")]
    for clave in elegidas:
        if clave not in todas:
            print(f"Pregunta desconocida: {clave}", file=sys.stderr)
            continue
        try:
            todas[clave]()
        except Exception as e:  # una pregunta fallida no detiene las demás
            print(f"[error] pregunta {clave}: {type(e).__name__}: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
