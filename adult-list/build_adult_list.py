#!/usr/bin/env python3
"""
Genera la lista de contenido adulto que se baja Vuelve para ordenador (`adult-domains.txt` y su
copia comprimida `adult-domains.txt.gz`) y, con `--review`, lo que conviene mirar a mano.

## Por qué una lista nuestra y no una pública tal cual
Las listas públicas de porno no las revisa nadie a mano: juntan otras listas y clasificadores
automáticos que marcan como «adulto» revistas (cosmopolitan.com), citas (Tinder), tiendas o
manga generalista. Hasta octubre de 2026 la app se bajaba una pública directamente, y un error
nuevo suyo llegaba a todos sin que nadie lo viera.

## Las fuentes y cómo se juntan (18/12/2026)
Siete listas mantenidas por gente distinta. Se comparó cada una con el millón de webs más
visitadas (Tranco) y con `nunca_bloquear.txt`: las cinco «principales» casi no se equivocan; las
dos «amplias» traen mucho más, pero también webs que no son porno (analítica, portales, lencería).

    principales: The Block List Project · StevenBlack/hosts · OISD NSFW · HaGeZi NSFW · ShadowWhisperer
    amplias:     Bon-Appetit/porn-domains · UT1 (Universidad de Toulouse, categoría «adult»)

Un dominio entra si NO está en `nunca_bloquear.txt` y además:
  1. está en la semilla de adult.rs o en `revisadas.txt` (miradas a mano: sí son porno); o
  2. NO está entre el millón de webs más visitadas, y lo trae una principal o lo traen dos listas
     cualesquiera: un error ahí no le estorba a nadie, y lo que se gana es cubrir la cola larga
     (espejos, webs nuevas); o
  3. SÍ está entre las más visitadas, que es donde un error se nota, y:
       - lo traen The Block List Project o StevenBlack (la base revisada en octubre), o
       - coinciden 3 listas o más, o
       - su nombre ya dice lo que es (porn, xxx, hentai, bokep…) y lo traen dos listas o una
         principal.
Las visitadas que no llegan van a `out/revisar.txt`; las que se miran a mano y sí son porno, a
`revisadas.txt`, y las que no, a `nunca_bloquear.txt`.
La parte «amplia» de UT1 que nadie más confirma (unos cuatro millones de dominios, la mayoría
caducados) se queda fuera: multiplicaría por cinco la descarga sin proteger de nada que se visite.

Además, nunca entra un sufijo público (blogspot.com, github.io…: bloquearía a todos sus usuarios)
salvo los de nombre porno de ADULT_SUFFIXES, y antes de escribir nada se comprueba que están las
webs porno de siempre y que no está ninguna de las que nunca deben caer (CANARIOS).

`nunca_bloquear.txt` va además DENTRO del programa (`adult::NEVER_BLOCK`), así que aunque la app
tuviera que tirar de una lista pública (si la nuestra no contesta), tampoco se colarían esos errores.

## Uso (desde la raíz del repo, o desde la carpeta adult-list del repositorio de versiones)
    python tools/adult-list/build_adult_list.py            # escribe tools/adult-list/out/
    python tools/adult-list/build_adult_list.py --review   # y además out/revisar.txt
    python tools/adult-list/build_adult_list.py --cached   # sin volver a bajar las fuentes

## Publicar (sin versión nueva de la app)
La lista vive en una release aparte del repositorio de versiones, marcada como prerelease para
que nunca sea «la última» (el actualizador de la app lee `releases/latest`):

    gh release upload adult-list tools/adult-list/out/adult-domains.txt tools/adult-list/out/adult-domains.txt.gz --repo RoninZULU/vuelve-releases --clobber

Desde el 18/12/2026 lo hace sola cada lunes una tarea del repositorio de versiones
(`.github/workflows/adult-list.yml`), con una copia de este script, de `nunca_bloquear.txt`, de
`revisadas.txt` y de la semilla (`semilla.txt`) en su carpeta `adult-list/`; la tarea es
`adult-list.yml`, de esta carpeta. Si cambias uno de esos ficheros aquí, cópialo allí también
(`--sync <carpeta del repo de versiones>` lo hace) y sube el cambio a ese repositorio. Subir la
tarea pide que `gh` tenga el permiso `workflow` (`gh auth refresh -h github.com -s workflow`).
"""

import argparse
import csv
import gzip
import io
import json
import re
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"
OUT = HERE / "out"


def find_repo_file(*candidates: Path) -> Path:
    """El mismo script corre en el repo de la app y en el de versiones: busca donde esté."""
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


NEVER = find_repo_file(HERE.parents[1] / "crates" / "vuelve-core" / "data" / "nunca_bloquear.txt", HERE / "nunca_bloquear.txt")
ADULT_RS = HERE.parents[1] / "crates" / "vuelve-core" / "src" / "adult.rs"
SEED_TXT = HERE / "semilla.txt"
REVIEWED = HERE / "revisadas.txt"

# (nombre, url, principal). La de Bon-Appetit cambia de nombre a propósito: se lee de su meta.json.
SOURCES = [
    ("blocklistproject", "https://raw.githubusercontent.com/blocklistproject/Lists/master/porn.txt", True),
    ("stevenblack", "https://raw.githubusercontent.com/StevenBlack/hosts/master/alternates/porn-only/hosts", True),
    ("oisd", "https://nsfw.oisd.nl/domainswild", True),
    ("hagezi", "https://raw.githubusercontent.com/hagezi/dns-blocklists/main/wildcard/nsfw-onlydomains.txt", True),
    ("shadowwhisperer", "https://raw.githubusercontent.com/ShadowWhisperer/BlockLists/master/Lists/Adult", True),
    ("bonappetit", "meta:https://raw.githubusercontent.com/Bon-Appetit/porn-domains/main/meta.json", False),
    ("ut1", "tar:https://dsi.ut-capitole.fr/blacklists/download/adult.tar.gz", False),
]
# La base de octubre: lo suyo ya se revisó entero contra el millón de webs más visitadas.
BASE = {"blocklistproject", "stevenblack"}
# Por debajo de esto, la descarga ha fallado (o la lista se ha vaciado): no se publica nada.
MIN_PER_SOURCE = {"blocklistproject": 500_000, "stevenblack": 30_000, "oisd": 200_000, "hagezi": 50_000,
                  "shadowwhisperer": 100_000, "bonappetit": 200_000, "ut1": 1_000_000}

LICENSES = [
    "The Block List Project, porn.txt (Unlicense) — https://github.com/blocklistproject/Lists",
    "StevenBlack/hosts, porn-only (MIT) — https://github.com/StevenBlack/hosts",
    "OISD NSFW (GPL-3.0) — https://oisd.nl",
    "HaGeZi DNS Blocklists, NSFW (GPL-3.0) — https://github.com/hagezi/dns-blocklists",
    "ShadowWhisperer BlockLists, Adult (Unlicense) — https://github.com/ShadowWhisperer/BlockLists",
    "Bon-Appetit/porn-domains (CC BY-SA 4.0) — https://github.com/Bon-Appetit/porn-domains",
    "UT1, Université Toulouse Capitole, categoría adult (CC BY-SA 4.0) — https://dsi.ut-capitole.fr/blacklists/",
]

PUBLISHED = "https://github.com/RoninZULU/vuelve-releases/releases/download/adult-list/adult-domains.txt"
TRANCO = "https://tranco-list.eu/top-1m.csv.zip"
PSL = "https://publicsuffix.org/list/public_suffix_list.dat"

# Sufijos públicos con nombre de porno: zonas de subdominios porno (algo.sex.pl), se bloquean
# enteros. Cualquier otro sufijo público que traiga una fuente se descarta.
ADULT_SUFFIXES = {"sex.hu", "sex.pl", "szex.hu", "pussycat.jp", "cutegirl.jp"}

# Trozos de nombre que no dejan duda, en inglés y en los idiomas de donde más espejos salen
# (indonesio «bokep», vietnamita «phim sex», tagalo «sulasok», hindi «maal»…). Sólo cuentan si
# además lo dicen dos listas, o una de las principales. Nada de «sex» dentro de sussex, essex,
# unisex o sexta; ni «dick» (Dick's Sporting Goods), «naked» (vinos), «adult» (Adult Swim),
# «cum» (document) o «lust» (illustration) sueltos.
EXPLICIT = re.compile(
    r"porn|xxx|hentai|xvideo|xhamster|xnxx|nsfw|milf|fuck|pussy|onlyfans|chaturbate|stripchat|"
    r"camsoda|bongacams|livejasmin|erotic|erotik|nude(?!ln)|boobs?\b|sexcam|sexvid|sextube|sexchat|sextape|"
    r"redtube|youporn|spankbang|eporner|rule34|r34|nhentai|doujin|bdsm|fetish|escort|camgirl|"
    r"(?<!sus)(?<!es)(?<!les)(?<!wes)(?<!uni)(?<!middle)sex(?!t)|"
    r"bokep|phimheo|phimsex|vlxx|vlxvn|sulasok|kantot|jakol|iyot|pinay|maal|mms|kamababa|auntymaza|"
    r"masa49|lol49|fsiblog|porevo|russkoe|missav|jav(?!a|elin)|yadong|antarvasna|uncens|sikis|seks|"
    r"xh(zone|link|tv|net|network|plus|design|group|access|club|pro|box|mediacdn|amptal|live|web|simple)|(go|web|green|get)xh|"
    r"fap|slut|horny|(^|\.)lust|(^|\.)cum|(^|\.)ero(-|manga|douga|gazou|anime|video|tube|comic)"
)

# Lo que tiene que estar (si falta, una fuente se ha roto) y lo que nunca puede caer.
CANARY_IN = ["pornhub.com", "xvideos.com", "xhamster.com", "xnxx.com", "onlyfans.com", "chaturbate.com",
             "stripchat.com", "spankbang.com", "eporner.com", "youporn.com"]
CANARY_OUT = ["google.com", "youtube.com", "wikipedia.org", "reddit.com", "x.com", "twitter.com",
              "instagram.com", "facebook.com", "tiktok.com", "twitch.tv", "discord.com", "github.com",
              "amazon.com", "apple.com", "microsoft.com", "netflix.com", "spotify.com", "whatsapp.com",
              "telegram.org", "tinder.com", "bumble.com", "cosmopolitan.com", "character.ai",
              "blogspot.com", "tumblr.com", "pixiv.net", "steampowered.com", "patreon.com",
              "deviantart.com", "imgur.com", "archive.org", "cloudflare.com", "googleapis.com"]
# Respecto de la publicada, la nueva no puede encoger ni crecer de golpe sin que alguien lo mire.
MAX_SHRINK = 0.85
MAX_GROW = 1.5

DOMAIN = re.compile(r"[a-z0-9]([a-z0-9_-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9_-]*[a-z0-9])?)+")


def normalize(raw: str):
    """Igual que `adult::normalize` en Rust: minúsculas, sin `www.` ni punto final."""
    d = raw.strip().lower().strip(".")
    if d.startswith("*."):
        d = d[2:]
    if d.startswith("www."):
        d = d[4:]
    if len(d) > 253 or "." not in d or not DOMAIN.fullmatch(d) or d.replace(".", "").isdigit():
        return None
    return d


def parse(text: str) -> set:
    """Formato hosts ("0.0.0.0 dominio"), adblock ("||dominio^") o un dominio por línea."""
    out = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("!"):
            continue
        if line.startswith("||"):
            line = line[2:].split("^", 1)[0].split("$", 1)[0]
        parts = line.split()
        candidate = parts[1] if len(parts) >= 2 and parts[0] in ("0.0.0.0", "127.0.0.1") else parts[0]
        d = normalize(candidate)
        if d and d not in ("localhost", "0.0.0.0"):
            out.add(d)
    return out


def seed() -> set:
    """La semilla de adult.rs (lo que todo el mundo conoce), o su copia en el repo de versiones."""
    if ADULT_RS.exists():
        text = ADULT_RS.read_text(encoding="utf-8")
        block = text.split("pub const SEED: &[&str] = &[", 1)[1].split("];", 1)[0]
        raw = re.findall(r'"([^"]+)"', block)
    else:
        raw = SEED_TXT.read_text(encoding="utf-8").split()
    return {d for d in (normalize(m) for m in raw) if d}


def reviewed() -> set:
    """`revisadas.txt`: visitadas que una o dos listas traen y que se miraron a mano (sí son porno)."""
    if not REVIEWED.exists():
        return set()
    return {d for d in (normalize(l.split("#", 1)[0]) for l in REVIEWED.read_text(encoding="utf-8").splitlines()) if d}


def never_block():
    whole, exact = set(), set()
    for line in NEVER.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if not line:
            continue
        if line.startswith("="):
            d = normalize(line[1:])
            if d:
                exact.add(d)
        else:
            d = normalize(line)
            if d:
                whole.add(d)
    return whole, exact


def under(domain: str, parents: set) -> bool:
    """El dominio o alguno de sus padres (sin llegar al TLD) está en `parents`."""
    labels = domain.split(".")
    return any(".".join(labels[i:]) in parents for i in range(len(labels) - 1))


def fetch(url: str, timeout: int = 300) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "vuelve-adult-list"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def source_text(name: str, url: str, cached: bool) -> str:
    """El texto de una fuente; con `cached`, el de la última descarga."""
    CACHE.mkdir(exist_ok=True)
    path = CACHE / f"{name}.txt"
    if cached and path.exists():
        return path.read_text(encoding="utf-8", errors="ignore")
    is_tar = url.startswith("tar:")
    if url.startswith("meta:"):
        meta = json.loads(fetch(url[5:]))
        url = meta["blocklist"]["raw_url"]
    url = url.removeprefix("tar:")
    print(f"  bajando {url}")
    data = fetch(url)
    if is_tar:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            member = next(m for m in tar.getmembers() if m.name.endswith("/domains") and m.isfile())
            data = tar.extractfile(member).read()
    text = data.decode("utf-8", errors="ignore")
    path.write_text(text, encoding="utf-8")
    return text


def tranco(cached: bool) -> dict:
    """Dominio → puesto en el millón de webs más visitadas."""
    path = CACHE / "tranco.zip"
    if not (cached and path.exists()):
        print(f"  bajando {TRANCO}")
        path.write_bytes(fetch(TRANCO))
    rank = {}
    with zipfile.ZipFile(path) as z:
        for row in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8")):
            d = normalize(row[1])
            if d and d not in rank:
                rank[d] = int(row[0])
    return rank


def public_suffixes(cached: bool) -> set:
    path = CACHE / "psl.dat"
    if not (cached and path.exists()):
        path.write_bytes(fetch(PSL, 60))
    text = path.read_text(encoding="utf-8")
    return {line.strip().lstrip("*.!") for line in text.splitlines() if line.strip() and not line.startswith("//")}


def published_count() -> int | None:
    try:
        return len(parse(fetch(PUBLISHED).decode("utf-8", errors="ignore")))
    except Exception as error:  # La primera vez no hay; si GitHub no contesta, no se compara.
        print(f"  (sin lista publicada con la que comparar: {error})")
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--review", action="store_true", help="escribir también out/revisar.txt")
    ap.add_argument("--cached", action="store_true", help="usar las fuentes ya bajadas en .cache")
    ap.add_argument("--no-compare", action="store_true", help="no comparar con la lista publicada")
    ap.add_argument("--sync", metavar="CARPETA", help="copiar script, nunca_bloquear, revisadas y semilla al repo de versiones")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if args.sync:
        dest = Path(args.sync) / "adult-list"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(__file__, dest / "build_adult_list.py")
        shutil.copy2(NEVER, dest / "nunca_bloquear.txt")
        if REVIEWED.exists():
            shutil.copy2(REVIEWED, dest / "revisadas.txt")
        (dest / "semilla.txt").write_text("\n".join(sorted(seed())) + "\n", encoding="utf-8", newline="\n")
        workflows = Path(args.sync) / ".github" / "workflows"
        workflows.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HERE / "adult-list.yml", workflows / "adult-list.yml")
        print(f"Copiado a {dest} y la tarea semanal a {workflows}")
        return 0

    print("Fuentes:")
    lists = {}
    for name, url, _ in SOURCES:
        lists[name] = parse(source_text(name, url, args.cached))
        print(f"  {name}: {len(lists[name]):,}")
        if len(lists[name]) < MIN_PER_SOURCE[name]:
            print(f"ERROR: {name} trae demasiado pocos dominios; la descarga ha fallado. No se escribe nada.")
            return 1
    principal = {name for name, _, p in SOURCES if p}
    s, yes = seed(), reviewed()
    whole, exact = never_block()
    rank = tranco(args.cached)
    suffixes = public_suffixes(args.cached)
    print(f"  semilla: {len(s):,} · revisadas a mano: {len(yes):,} · nunca_bloquear: {len(whole) + len(exact):,} · Tranco: {len(rank):,}")

    votes: dict[str, int] = {}
    by_principal: set = set()
    for name, domains in lists.items():
        for d in domains:
            votes[d] = votes.get(d, 0) + 1
        if name in principal:
            by_principal |= domains
    base = lists["blocklistproject"] | lists["stevenblack"]

    final, pending = set(), []
    for d in set(votes) | s | yes:
        if d in exact or under(d, whole):
            continue
        if d in suffixes and d not in ADULT_SUFFIXES:
            continue
        v = votes.get(d, 0)
        if d in s or d in yes:
            final.add(d)
        elif d not in rank:
            if d in by_principal or v >= 2:
                final.add(d)
        elif d in base or v >= 3 or ((v >= 2 or d in by_principal) and EXPLICIT.search(d)):
            final.add(d)
        else:
            pending.append(d)
    print(f"Quedan {len(final):,} dominios · visitadas sin confirmar (fuera): {len(pending):,}")

    # Comprobaciones antes de escribir: una lista rota no sale de aquí.
    missing = [d for d in CANARY_IN if not under(d, final)]
    wrong = [d for d in CANARY_OUT if under(d, final)]
    lost = sorted(d for d in s if d not in final and not (d in exact or under(d, whole)))
    if missing or wrong or lost:
        print(f"ERROR: faltan {missing} · sobran {wrong} · semilla perdida {lost}. No se escribe nada.")
        return 1
    if not args.no_compare:
        before = published_count()
        if before and not (MAX_SHRINK * before <= len(final) <= MAX_GROW * before):
            print(f"ERROR: la publicada tiene {before:,} y la nueva {len(final):,}: cambio demasiado grande. No se escribe nada.")
            return 1

    OUT.mkdir(exist_ok=True)
    header = [
        "# Vuelve — lista de contenido adulto (un dominio por línea; bloquea también sus subdominios).",
        f"# Generada el {date.today().isoformat()} con build_adult_list.py: {len(final):,} dominios.",
        "# Juntada de estas listas públicas, sin las webs que no son porno (nunca_bloquear.txt, revisado",
        "# a mano) y exigiendo que varias coincidan en las webs más visitadas:",
        *(f"#   {l}" for l in LICENSES),
        "# Esta recopilación se distribuye bajo GPL-3.0 (compatible con todas las anteriores).",
    ]
    body = ("\n".join(header + sorted(final)) + "\n").encode("utf-8")
    (OUT / "adult-domains.txt").write_bytes(body)
    (OUT / "adult-domains.txt.gz").write_bytes(gzip.compress(body, compresslevel=9, mtime=0))
    state = {
        "fecha": date.today().isoformat(),
        "dominios": len(final),
        "fuentes": {k: len(v) for k, v in lists.items()},
        "visitadas_sin_confirmar": len(pending),
        "mb": round(len(body) / 1e6, 1),
        "mb_gz": round((OUT / "adult-domains.txt.gz").stat().st_size / 1e6, 1),
    }
    (OUT / "estado.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Escrito out/adult-domains.txt ({state['mb']} MB) y .gz ({state['mb_gz']} MB)")

    if args.review:
        rows = []
        for d in sorted(pending, key=lambda d: rank[d]):
            who = ",".join(name for name, dom in lists.items() if d in dom)
            rows.append(f"{rank[d]}\t{votes.get(d, 0)}\t{d}\t{who}")
        (OUT / "revisar.txt").write_text("puesto\tlistas\tdominio\tcuáles\n" + "\n".join(rows) + "\n", encoding="utf-8")
        print(f"  {len(rows):,} visitadas que revisar → out/revisar.txt (las que sean porno, a revisadas.txt)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
