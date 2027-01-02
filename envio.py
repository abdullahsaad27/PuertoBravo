#!/usr/bin/env python3
"""Sends the Arabic translation of Puerto Bravo to the original project, one pull request at a time.

It runs in GitHub Actions, in the fork (see .github/workflows/arabe-envio.yml on main). It uses only the standard library.

    envio.py decidir      looks at the pull requests and says what comes next: nada, abrir or parar
    envio.py preparar     writes the files of the next batch and the text of its pull request
    envio.py comprobar    runs the project's own check on a copy of its newest main
    envio.py llave        says whether the key works (never prints it)
    envio.py abrir        pushes the branch and opens the pull request
    envio.py anotar       writes down that one of the other steps failed

Everything it reads from the original project is data: who wrote a comment is checked, and only the word «split» means anything.
"""
import datetime
import json
import math
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
API = os.environ.get("ENVIO_API", "https://api.github.com")
ORIGINAL = "hxebolax/PuertoBravo"
DUENO = "hxebolax"                                # the only one whose «split» counts
USUARIO = "abdullahsaad27"
RAMA_ANTERIOR = "traduccion-arabe-2"              # batch 2, pull request 350: nothing goes out before it is merged
RAMA_GRANDE = "traduccion-arabe-3"
RAMA_PEQUENA = "traduccion-arabe-3-%d"
RAMA_BASE = "arabe-base"                          # a commit of the original project that the fork already has
TAMANO = 5000                                     # texts in each file of the big batch
PEQUENA = 1650                                    # texts in each small batch: the size the owner asked for in pull request 350
HECHOS = "traduccion/ar/hechos"
MALOS = {"failure", "timed_out", "startup_failure", "cancelled"}


class Parada(Exception):
    """Something only a person can settle: the tool opens nothing more until it is told to go on."""


# ------------------------------------------------------------------------------------------------ GitHub
def pedir(ruta, llave=None, datos=None):
    """GET, or POST when there is data. Returns (json, headers)."""
    cab = {"Accept": "application/vnd.github+json", "User-Agent": "arabe-envio", "X-GitHub-Api-Version": "2022-11-28"}
    llave = llave or os.environ.get("LECTURA")
    if llave:
        cab["Authorization"] = "Bearer " + llave
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    req = urllib.request.Request(API + ruta, data=cuerpo, headers=cab, method="POST" if datos is not None else "GET")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r), dict((k.lower(), v) for k, v in r.headers.items())


def todos(ruta):
    """Every page of a list."""
    out, pagina = [], 1
    while True:
        d, _ = pedir(f"{ruta}{'&' if '?' in ruta else '?'}per_page=100&page={pagina}")
        lista = d["check_runs"] if isinstance(d, dict) else d
        out += lista
        if len(lista) < 100:
            return out
        pagina += 1


def peticion(rama):
    """The newest pull request opened from that branch of the fork, or None."""
    d, _ = pedir(f"/repos/{ORIGINAL}/pulls?state=all&head={USUARIO}:{rama}&per_page=100")
    d = [p for p in d if p["head"]["ref"] == rama and p["user"]["login"].lower() == USUARIO]
    return max(d, key=lambda p: p["number"]) if d else None


def dijo_split(num):
    """Did the owner himself write a comment that is the word «split», or begins with it?"""
    return any(c["user"]["login"].lower() == DUENO and re.match(r"\W*split\b", c["body"] or "", re.I)
               for c in todos(f"/repos/{ORIGINAL}/issues/{num}/comments"))


def cerro(num):
    d, _ = pedir(f"/repos/{ORIGINAL}/issues/{num}")
    return ((d.get("closed_by") or {}).get("login") or "").lower()


def mirar_abierta(p):
    """An open pull request: wait, unless changes were asked for or a check failed."""
    num = p["number"]
    ultimo = {}
    for r in todos(f"/repos/{ORIGINAL}/pulls/{num}/reviews"):
        if r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED") and r.get("user"):
            ultimo[r["user"]["login"]] = r["state"]
    if "CHANGES_REQUESTED" in ultimo.values():
        raise Parada(f"طُلبت تعديلات على الطلب {num}.")
    for c in todos(f"/repos/{ORIGINAL}/commits/{p['head']['sha']}/check-runs"):
        if c["status"] == "completed" and c["conclusion"] in MALOS:
            raise Parada(f"فشل فحص على الطلب {num}.")
    return {"accion": "nada", "motivo": f"الطلب {num} مفتوح وينتظر {DUENO}."}


def decidir(pequenas=False):
    """What comes next, read from the pull requests themselves. «pequenas»: the user said to go on in small batches."""
    p = peticion(RAMA_ANTERIOR)
    if p is None:
        raise Parada("لم أجد طلب الدفعة الثانية.")
    if p["state"] == "open":
        return mirar_abierta(p)
    if not p["merged_at"]:
        raise Parada(f"أُغلق الطلب {p['number']} دون دمج.")
    p = peticion(RAMA_GRANDE)
    if p is None and not pequenas:
        return {"accion": "abrir", "modo": "grande", "rama": RAMA_GRANDE, "numero": 0, "motivo": "دُمجت الدفعة الثانية: حان وقت الدفعة الكبيرة."}
    if p and p["state"] == "open":
        return mirar_abierta(p)
    if p and p["merged_at"]:
        return {"accion": "nada", "fin": True, "motivo": f"دُمج الطلب {p['number']}: انتهى الإرسال كله."}
    if not pequenas and not (cerro(p["number"]) == DUENO and dijo_split(p["number"])):
        raise Parada(f"أُغلق الطلب {p['number']} دون دمج ودون كلمة split من {DUENO}.")
    n = 1
    while True:
        p = peticion(RAMA_PEQUENA % n)
        if p is None:
            return {"accion": "abrir", "modo": "pequeno", "rama": RAMA_PEQUENA % n, "numero": n, "motivo": f"حان وقت الدفعة الصغيرة {n}."}
        if p["state"] == "open":
            return mirar_abierta(p)
        if not p["merged_at"]:
            raise Parada(f"أُغلق الطلب {p['number']} دون دمج.")
        n += 1


# ------------------------------------------------------------------------------------------------ the batch
def leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def completo():
    """The whole translation, kept in several files so that none is too big to open."""
    out = {}
    for f in sorted(os.listdir(os.path.join(AQUI, "datos"))):
        if f.endswith(".json"):
            out.update(leer(os.path.join(AQUI, "datos", f)))
    return out


def preparar(original, salida, modo, numero):
    """Writes the next batch for the newest main, which is in «original». Returns None when there is nothing left to send."""
    origen = leer(os.path.join(original, "traduccion", "origen.json"))
    ya = set()
    carpeta = os.path.join(original, *HECHOS.split("/"))
    for f in sorted(os.listdir(carpeta)):
        if f.startswith("lote_") and f.endswith(".json"):
            ya |= set(leer(os.path.join(carpeta, f)))
    cat = os.path.join(original, "traduccion", "ar", "ar.json")          # the joined catalogue, if the project already made it
    if os.path.exists(cat):
        ya |= set(leer(cat)["textos"])
    todo = completo()
    faltan = [k for k in origen if k not in ya and not (todo.get(k) or "").strip()]
    resto = [(k, v) for k, v in todo.items() if k in origen and k not in ya and v.strip()]
    if not resto:
        return None
    texto = "pequeno"
    if modo == "grande":
        texto = "grande"
        if faltan:                                                     # the text says that nothing is missing: then it must be so
            texto = "grande_nuevos"
            if not os.path.exists(os.path.join(AQUI, "textos", texto + ".md")):
                raise Parada(f"ظهر في اللعبة {len(faltan)} نصًا جديدًا بلا تعريب، ونص الطلب يقول إن شيئًا لا ينقص.")
        partes = [resto[i:i + TAMANO] for i in range(0, len(resto), TAMANO)]
        nombres = [f"lote_03_{i:02d}.json" for i in range(1, len(partes) + 1)]
    else:
        partes, nombres = [resto[:PEQUENA]], [f"lote_03_p{numero:02d}.json"]
    total = numero - 1 + math.ceil(len(resto) / PEQUENA) if modo == "pequeno" else 1
    with open(os.path.join(AQUI, "textos", texto + ".md"), encoding="utf-8") as f:
        cuerpo = f.read()
    titulo, cuerpo = cuerpo.split("\n", 1)
    titulo = titulo.lstrip("# ").replace("(number of total)", f"({numero} of {total})")
    cuerpo = cuerpo.replace("{faltan}", f"{len(faltan):,}")
    shutil.rmtree(salida, ignore_errors=True)
    os.makedirs(os.path.join(salida, "hechos"))
    for nombre, parte in zip(nombres, partes):
        if os.path.exists(os.path.join(carpeta, nombre)):
            raise Parada(f"في المشروع ملف بالاسم نفسه: {nombre}.")
        with open(os.path.join(salida, "hechos", nombre), "w", encoding="utf-8", newline="\n") as f:
            json.dump(dict(parte), f, ensure_ascii=False, indent=1)
            f.write("\n")
    info = {"modo": modo, "numero": numero, "total": total, "textos": sum(map(len, partes)), "faltan": len(faltan), "titulo": titulo.strip(), "cuerpo": cuerpo.strip() + "\n", "archivos": nombres}
    with open(os.path.join(salida, "lote.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=1)
    return info


def comprobar(original, salida):
    """The project's own check, on its newest main with the batch inside."""
    info = leer(os.path.join(salida, "lote.json"))
    for carpeta in ("hechos", "extra"):                                # «extra»: in a trial, the batch that is not merged yet
        for f in sorted(os.listdir(os.path.join(salida, carpeta))) if os.path.isdir(os.path.join(salida, carpeta)) else []:
            shutil.copy(os.path.join(salida, carpeta, f), os.path.join(original, *HECHOS.split("/"), f))
    r = subprocess.run([sys.executable, "herramientas/i18n/fusionar.py", "--idioma", "ar"], cwd=original, capture_output=True, text=True, encoding="utf-8")
    print(r.stdout[-2000:], r.stderr[-2000:])
    m = re.search(r"Por revisar: (\d+)\. Sin traducir: (\d+) de (\d+)", r.stdout)
    if r.returncode or not m:
        raise Parada("لم يعمل فحص المشروع كما كان.")
    revisar, faltan = int(m[1]), int(m[2])
    if revisar:
        raise Parada(f"وجد فحص المشروع {revisar} نصًا يحتاج إلى مراجعة.")
    if info["modo"] == "grande" and faltan != info["faltan"]:
        raise Parada(f"وجد فحص المشروع {faltan} نصًا ناقصًا، والمتوقع {info['faltan']}.")
    return info


# ------------------------------------------------------------------------------------------------ the key, and opening
def llave():
    """Is the key the user's own, and can it open pull requests? Says when it expires."""
    try:
        d, cab = pedir("/user", llave=os.environ["LLAVE"])
    except urllib.error.HTTPError as e:
        raise Parada("المفتاح لا يعمل: انتهت مدته أو نُسخ ناقصًا." if e.code == 401 else f"لم أستطع فحص المفتاح: الرمز {e.code}.") from None
    if d["login"].lower() != USUARIO:
        raise Parada(f"المفتاح لحساب آخر، لا لحساب {USUARIO}.")
    permisos = {s.strip() for s in cab.get("x-oauth-scopes", "").split(",")}
    if not permisos & {"public_repo", "repo"}:
        raise Parada("ينقص المفتاح الإذن public_repo.")
    fin = cab.get("github-authentication-token-expiration", "")
    return "المفتاح يعمل." + (f" تنتهي مدته في {fin[:10]}." if fin else "")


def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def abrir(fork, salida, rama):
    """Pushes the branch to the fork and opens the pull request. «fork» is a clone at RAMA_BASE that can push."""
    info = leer(os.path.join(salida, "lote.json"))
    if peticion(rama) is not None:
        return "للدفعة طلب مفتوح من قبل. لم أفعل شيئًا."
    existe = bool(git("ls-remote", "--heads", "origin", rama, cwd=fork))
    if existe:                                                         # a try that stopped half way: go on from it, never rewrite it
        git("fetch", "-q", "--depth", "1", "origin", rama, cwd=fork)
        git("checkout", "-q", "-B", rama, "FETCH_HEAD", cwd=fork)
    else:
        git("checkout", "-q", "-B", rama, cwd=fork)
    destino = os.path.join(fork, *HECHOS.split("/"))
    for f in os.listdir(destino):
        if f.startswith("lote_03_"):
            os.remove(os.path.join(destino, f))
    for f in info["archivos"]:
        shutil.copy(os.path.join(salida, "hechos", f), destino)
    git("add", "-A", HECHOS, cwd=fork)
    if git("status", "--porcelain", cwd=fork):
        git("-c", f"user.name={USUARIO}", "-c", f"user.email={USUARIO}@users.noreply.github.com", "commit", "-q", "-m",
            f"{info['titulo']} ({info['textos']} textos)\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>", cwd=fork)
    git("push", "-q", "origin", f"HEAD:refs/heads/{rama}", cwd=fork)
    base, _ = pedir(f"/repos/{ORIGINAL}")
    # maintainer_can_modify stays off: in a fork with workflows it would also let others reach the fork's secrets
    try:
        d, _ = pedir(f"/repos/{ORIGINAL}/pulls", llave=os.environ["LLAVE"],
                     datos={"title": info["titulo"], "body": info["cuerpo"], "head": f"{USUARIO}:{rama}", "base": base["default_branch"], "maintainer_can_modify": False})
    except urllib.error.HTTPError as e:
        raise Parada(f"لم يقبل GitHub فتح الطلب: الرمز {e.code}.") from None
    return f"فُتح الطلب {d['number']}: {d['html_url']}"


# ------------------------------------------------------------------------------------------------ the state, and what is said
def estado():
    r = os.path.join(AQUI, "estado.json")
    return leer(r) if os.path.exists(r) else {"parado": None}


def guardar(e):
    with open(os.path.join(AQUI, "estado.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)
        f.write("\n")


def decir(t):
    print(t)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(t + "\n\n")


def salida_de_paso(**kv):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main(a):
    orden = a[0]
    if orden == "decidir":
        e, seguir = estado(), "--seguir" in a or "--pequenas" in a
        if "--pequenas" in a:
            e["pequenas"] = True
        if seguir:
            e["fallos"] = {}
            e["parado"] = None
            e["visto"] = e.get("motivo_visto")
        if e.get("parado"):
            decir(f"الأداة متوقفة. السبب: {e['parado']} للمتابعة شغّلها يدويًا واختر «متابعة بعد توقف».")
            salida_de_paso(accion="nada", cambio="no", quieta="si")
            return 0
        try:
            d = decidir(e.get("pequenas", False))
        except Parada as p:
            if str(p) == e.get("visto"):                                # the user already said to go on in spite of this one
                decir(f"{p} قلت إن الأداة تتابع، فهي تنتظر الآن.")
                guardar(e)
                salida_de_paso(accion="nada", cambio="si" if seguir else "no")
                return 0
            return parar(e, p)
        decir(d["motivo"])
        hoy, cambio = datetime.date.today(), seguir
        if (hoy - datetime.date.fromisoformat(e.get("latido", "2000-01-01"))).days >= 20:      # GitHub stops the schedule of a repository with no activity
            e["latido"], cambio = hoy.isoformat(), True
        guardar(e)
        salida_de_paso(accion=d["accion"], modo=d.get("modo", ""), rama=d.get("rama", ""), numero=d.get("numero", 0), cambio="si" if cambio else "no", quieta="si" if d.get("fin") else "no")
        return 0
    try:
        if orden == "preparar":
            info = preparar(a[1], a[2], a[3], int(a[4]))
            if info is None:
                decir("لم يبق شيء لإرساله: انتهى الإرسال كله.")
                salida_de_paso(hay="no")
                return 0
            decir(f"جُهزت الدفعة: {info['textos']} نصًا في {len(info['archivos'])} ملف. العنوان: {info['titulo']}")
            salida_de_paso(hay="si")
        elif orden == "comprobar":
            info = comprobar(a[1], a[2])
            decir(f"فحص المشروع على أحدث نسخة: لا نص يحتاج إلى مراجعة، والناقص {info['faltan']}.")
        elif orden == "llave":
            decir(llave())
        elif orden == "abrir":
            decir(abrir(a[1], a[2], a[3]))
        elif orden == "anotar":                                        # a job after the first one failed: leave it written down
            e, motivo, rama = estado(), a[1], a[2]
            fallos = e.setdefault("fallos", {})
            fallos[rama] = fallos.get(rama, 0) + 1
            if not motivo and fallos[rama] >= 3:
                motivo = "تكرر خطأ غير متوقع ثلاث مرات."
            if motivo:
                e.update(parado=motivo, motivo_visto=motivo, fecha=datetime.date.today().isoformat())
            guardar(e)
            decir(f"توقفت الأداة. السبب: {motivo}" if motivo else "حدث خطأ غير متوقع. تحاول الأداة مرة أخرى في الفحص التالي.")
    except Parada as p:
        decir(f"السبب: {p}")
        salida_de_paso(parada=str(p))
        return 1
    return 0


def parar(e, p):
    e.update(parado=str(p), motivo_visto=str(p), fecha=datetime.date.today().isoformat())
    guardar(e)
    decir(f"توقفت الأداة. السبب: {p} للمتابعة شغّلها يدويًا واختر «متابعة بعد توقف».")
    salida_de_paso(accion="parar", cambio="si", parada=str(p))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (urllib.error.URLError, TimeoutError) as error:
        if sys.argv[1] not in ("decidir", "llave"):
            raise
        decir(f"لم يُجب GitHub الآن ({error}). تحاول الأداة مرة أخرى في الفحص التالي.")
        salida_de_paso(accion="nada", cambio="no")
