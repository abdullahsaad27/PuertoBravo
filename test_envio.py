"""The tool against a pretend GitHub: nothing here reaches the network.   python3 -m unittest test_envio"""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse

import envio

UP = f"/repos/{envio.ORIGINAL}"


class Falso:
    """Pull requests, comments, reviews and checks, as the API gives them."""

    def __init__(self):
        self.prs, self.comentarios, self.revisiones, self.checks, self.cerro = [], {}, {}, {}, {}
        self.usuario, self.permisos, self.escritas = envio.USUARIO, "public_repo", []
        falso = self

        class M(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def responder(self, d, cod=200, cab=()):
                c = json.dumps(d).encode()
                self.send_response(cod)
                for k, v in cab:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(c)))
                self.end_headers()
                self.wfile.write(c)

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                q, p = urllib.parse.parse_qs(u.query), u.path
                if p == "/user":
                    if self.headers.get("Authorization") != "Bearer buena":
                        return self.responder({}, 401)
                    return self.responder({"login": falso.usuario}, cab=[("X-OAuth-Scopes", falso.permisos), ("github-authentication-token-expiration", "2027-04-02 10:00:00 UTC")])
                if p == UP:
                    return self.responder({"default_branch": "main"})
                if p == UP + "/pulls":
                    r = q["head"][0].split(":")[1]
                    return self.responder([x for x in falso.prs if x["head"]["ref"] == r])
                m = re.fullmatch(UP + r"/issues/(\d+)/comments", p)
                if m:
                    l, i = falso.comentarios.get(int(m[1]), []), int(q["page"][0])
                    return self.responder(l[(i - 1) * 100:i * 100])
                m = re.fullmatch(UP + r"/issues/(\d+)", p)
                if m:
                    return self.responder({"closed_by": {"login": falso.cerro.get(int(m[1]))}})
                m = re.fullmatch(UP + r"/pulls/(\d+)/reviews", p)
                if m:
                    return self.responder(falso.revisiones.get(int(m[1]), []))
                m = re.fullmatch(UP + r"/commits/(\w+)/check-runs", p)
                if m:
                    return self.responder({"check_runs": falso.checks.get(m[1], [])})
                self.responder({}, 404)

            def do_POST(self):
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                falso.escritas.append((self.path, d, self.headers.get("Authorization")))
                n = falso.pr(d["head"].split(":")[1])
                self.responder({"number": n, "html_url": f"https://example/{n}"}, 201)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), M)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        envio.API = f"http://127.0.0.1:{self.srv.server_port}"

    def pr(self, rama, estado="open", merged=False, cerro=None):
        n = 350 + len(self.prs)
        self.prs.append({"number": n, "state": "closed" if merged else estado, "merged_at": "x" if merged else None, "user": {"login": envio.USUARIO}, "head": {"ref": rama, "sha": f"s{n}"}})
        self.cerro[n] = cerro
        return n


class Base(unittest.TestCase):
    def setUp(self):
        self.g = Falso()
        self.addCleanup(self.g.srv.server_close)
        self.addCleanup(self.g.srv.shutdown)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.aqui = os.path.join(self.tmp, "envio")
        os.makedirs(os.path.join(self.aqui, "datos"))
        shutil.copytree(os.path.join(os.path.dirname(os.path.abspath(__file__)), "textos"), os.path.join(self.aqui, "textos"))
        viejo, envio.AQUI = envio.AQUI, self.aqui
        self.addCleanup(setattr, envio, "AQUI", viejo)
        os.environ.pop("GITHUB_STEP_SUMMARY", None)
        self.out = os.environ["GITHUB_OUTPUT"] = os.path.join(self.tmp, "out")

    def orden(self, *a):
        if os.path.exists(self.out):
            os.remove(self.out)
        self.rc = envio.main(list(a))
        return dict(l.split("=", 1) for l in open(self.out, encoding="utf-8").read().splitlines()) if os.path.exists(self.out) else {}


class Decidir(Base):
    def test_espera_la_segunda(self):
        self.g.pr("traduccion-arabe-2")
        self.assertEqual(self.orden("decidir")["accion"], "nada")

    def test_segunda_unida_abre_la_grande(self):
        self.g.pr("traduccion-arabe-2", merged=True)
        d = self.orden("decidir")
        self.assertEqual((d["accion"], d["modo"], d["rama"]), ("abrir", "grande", "traduccion-arabe-3"))

    def test_segunda_cerrada_para(self):
        self.g.pr("traduccion-arabe-2", "closed", cerro="hxebolax")
        self.assertEqual(self.orden("decidir")["accion"], "parar")
        self.assertEqual(self.orden("decidir"), {"accion": "nada", "cambio": "no", "quieta": "si"})        # said once

    def test_grande_abierta_espera_y_unida_acaba(self):
        self.g.pr("traduccion-arabe-2", merged=True)
        self.g.pr("traduccion-arabe-3")
        self.assertEqual(self.orden("decidir")["accion"], "nada")
        self.g.prs[1].update(state="closed", merged_at="x")
        self.assertEqual(self.orden("decidir")["accion"], "nada")

    def split(self, quien="hxebolax", texto="split", cerro="hxebolax"):
        self.g.pr("traduccion-arabe-2", merged=True)
        n = self.g.pr("traduccion-arabe-3", "closed", cerro=cerro)
        self.g.comentarios[n] = [{"user": {"login": "otro"}, "body": "x"}] * 100 + [{"user": {"login": quien}, "body": texto}]
        return self.orden("decidir")

    def test_split(self):
        for t in ("split", "Split.", "«split», please"):
            with self.subTest(t):
                self.g.prs.clear()
                d = self.split(texto=t)
                self.assertEqual((d["accion"], d["modo"], d["numero"], d["rama"]), ("abrir", "pequeno", "1", "traduccion-arabe-3-1"))

    def test_split_de_otro_no_vale(self):
        self.assertEqual(self.split(quien="otro")["accion"], "parar")

    def test_split_y_la_cierra_otro_no_vale(self):
        self.assertEqual(self.split(cerro="abdullahsaad27")["accion"], "parar")

    def test_cerrada_sin_split(self):
        self.assertEqual(self.split(texto="I don't want to split this")["accion"], "parar")
        self.assertEqual(self.orden("decidir", "--seguir")["accion"], "nada")
        self.assertEqual(self.orden("decidir", "--pequenas")["modo"], "pequeno")           # the user's own word
        self.assertEqual(self.orden("decidir")["modo"], "pequeno")

    def test_pequenas_sin_grande(self):
        self.g.pr("traduccion-arabe-2", merged=True)
        d = self.orden("decidir", "--pequenas")
        self.assertEqual((d["modo"], d["rama"]), ("pequeno", "traduccion-arabe-3-1"))
        self.assertEqual(self.orden("decidir")["modo"], "pequeno")
        self.g.pr("traduccion-arabe-3-1", merged=True)
        self.assertEqual(self.orden("decidir")["rama"], "traduccion-arabe-3-2")

    def test_pequenas_de_una_en_una(self):
        self.split()
        self.g.pr("traduccion-arabe-3-1")
        self.assertEqual(self.orden("decidir")["accion"], "nada")
        self.g.prs[-1].update(state="closed", merged_at="x")
        self.assertEqual(self.orden("decidir")["rama"], "traduccion-arabe-3-2")
        self.g.pr("traduccion-arabe-3-2", "closed", cerro="hxebolax")
        self.assertEqual(self.orden("decidir")["accion"], "parar")

    def test_cambios_pedidos(self):
        self.g.pr("traduccion-arabe-2", merged=True)
        n = self.g.pr("traduccion-arabe-3")
        self.g.revisiones[n] = [{"user": {"login": "hxebolax"}, "state": "APPROVED"}, {"user": {"login": "hxebolax"}, "state": "CHANGES_REQUESTED"}]
        self.assertEqual(self.orden("decidir")["accion"], "parar")
        self.g.revisiones[n].append({"user": {"login": "hxebolax"}, "state": "APPROVED"})
        self.assertEqual(self.orden("decidir")["accion"], "nada")
        self.assertTrue(envio.estado()["parado"])                                          # stays stopped until told
        self.orden("decidir", "--seguir")
        self.assertFalse(envio.estado()["parado"])

    def test_comprobacion_fallida(self):
        n = self.g.pr("traduccion-arabe-2")
        self.g.checks[f"s{n}"] = [{"status": "in_progress", "conclusion": None}, {"status": "completed", "conclusion": "success"}]
        self.assertEqual(self.orden("decidir")["accion"], "nada")
        self.g.checks[f"s{n}"].append({"status": "completed", "conclusion": "failure"})
        self.assertEqual(self.orden("decidir")["accion"], "parar")
        d = self.orden("decidir", "--seguir")                                              # told to go on: waits, does not stop again
        self.assertEqual(d["accion"], "nada")
        self.assertEqual(self.orden("decidir")["accion"], "nada")
        self.assertFalse(envio.estado()["parado"])

    def test_llave(self):
        os.environ["LLAVE"] = "buena"
        self.orden("llave"); self.assertEqual(self.rc, 0)
        self.g.permisos = "gist"
        self.orden("llave"); self.assertEqual(self.rc, 1)
        self.g.permisos, self.g.usuario = "repo", "otro"
        self.orden("llave"); self.assertEqual(self.rc, 1)
        os.environ["LLAVE"] = "mala"
        self.orden("llave"); self.assertEqual(self.rc, 1)

    def test_anotar(self):
        for i in range(3):
            self.orden("anotar", "", "r")
            self.assertEqual(bool(envio.estado()["parado"]), i == 2)


class Lote(Base):
    """Preparing, checking and opening, with real git and a small copy of the project."""

    def setUp(self):
        super().setUp()
        self.n = 23
        for n in ("TAMANO", "PEQUENA"):
            self.addCleanup(setattr, envio, n, getattr(envio, n))
            setattr(envio, n, 10)
        ar = {f"Texto {i}": f"نص {i}" for i in range(self.n)}
        ar["Viejo"] = "قديم"
        json.dump(ar, open(os.path.join(self.aqui, "datos", "a.json"), "w"))
        self.remoto, self.orig = os.path.join(self.tmp, "r.git"), os.path.join(self.tmp, "original")
        h = os.path.join(self.orig, *envio.HECHOS.split("/"))
        os.makedirs(h)
        self.origen = {f"Texto {i}": ["x"] for i in range(self.n)} | {"Hecho": ["x"]}
        self.guarda()
        json.dump({"Hecho": "تم"}, open(os.path.join(h, "lote_02.json"), "w"))
        self.herr = os.environ.get("PB_HERRAMIENTAS")
        if self.herr:
            shutil.copytree(self.herr, os.path.join(self.orig, "herramientas", "i18n"))
        g = lambda *a, cwd=self.orig: subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", *a], cwd=cwd, check=True, capture_output=True)
        g("init", "-q", "-b", "arabe-base"); g("add", "-A"); g("commit", "-q", "-m", "b")
        g("clone", "-q", "--bare", self.orig, self.remoto)
        self.fork = os.path.join(self.tmp, "fork")
        g("clone", "-q", "-b", "arabe-base", self.remoto, self.fork)
        self.sal = os.path.join(self.tmp, "lote")
        os.environ["LLAVE"] = "buena"

    def guarda(self):
        json.dump(self.origen, open(os.path.join(self.orig, "traduccion", "origen.json"), "w"))

    def info(self):
        return json.load(open(os.path.join(self.sal, "lote.json")))

    def test_grande(self):
        self.assertEqual(self.orden("preparar", self.orig, self.sal, "grande", "0")["hay"], "si")
        i = self.info()
        self.assertEqual((i["textos"], len(i["archivos"]), i["titulo"]), (self.n, 3, "Arabic: third batch, all the remaining texts"))
        self.assertNotIn("#", i["cuerpo"])
        if self.herr:
            self.orden("comprobar", self.orig, self.sal); self.assertEqual(self.rc, 0)
        self.orden("abrir", self.fork, self.sal, "traduccion-arabe-3"); self.assertEqual(self.rc, 0)
        (ruta, d, quien), = self.g.escritas
        self.assertEqual((ruta, d["head"], d["base"], quien), (UP + "/pulls", "abdullahsaad27:traduccion-arabe-3", "main", "Bearer buena"))
        self.assertIs(d["maintainer_can_modify"], False)
        arch = subprocess.run(["git", "diff", "--name-status", "arabe-base", "traduccion-arabe-3"], cwd=self.remoto, capture_output=True, text=True).stdout.split("\n")[:-1]
        self.assertEqual(arch, [f"A\t{envio.HECHOS}/lote_03_0{k}.json" for k in (1, 2, 3)])
        self.orden("abrir", self.fork, self.sal, "traduccion-arabe-3")
        self.assertEqual(len(self.g.escritas), 1)                                          # never twice

    def test_rama_a_medias(self):
        self.orden("preparar", self.orig, self.sal, "grande", "0")
        subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/traduccion-arabe-3"], cwd=self.fork, check=True)
        self.orden("abrir", self.fork, self.sal, "traduccion-arabe-3")
        self.assertEqual((self.rc, len(self.g.escritas)), (0, 1))

    def test_textos_nuevos_paran_la_grande(self):
        self.origen["Nuevo"] = ["x"]; self.guarda()
        os.path.exists(os.path.join(self.aqui, "textos", "grande_nuevos.md")) and os.remove(os.path.join(self.aqui, "textos", "grande_nuevos.md"))
        d = self.orden("preparar", self.orig, self.sal, "grande", "0")
        self.assertEqual(self.rc, 1); self.assertIn("parada", d)

    def test_textos_nuevos_con_texto_aprobado(self):
        self.origen["Nuevo"] = ["x"]; self.guarda()
        open(os.path.join(self.aqui, "textos", "grande_nuevos.md"), "w").write("# T\n\nfaltan {faltan}\n")
        self.orden("preparar", self.orig, self.sal, "grande", "0")
        self.assertEqual(self.info()["cuerpo"], "faltan 1\n")
        if self.herr:
            self.orden("comprobar", self.orig, self.sal); self.assertEqual(self.rc, 0)

    def test_pequenas(self):
        vistos, h = {}, os.path.join(self.orig, *envio.HECHOS.split("/"))
        del self.origen["Texto 3"]; self.origen["Nuevo"] = ["x"]; self.guarda()             # the game changed meanwhile
        for k in (1, 2, 3):
            self.orden("preparar", self.orig, self.sal, "pequeno", str(k))
            i = self.info()
            self.assertEqual(i["titulo"], f"Arabic: next batch ({k} of 3)")
            f, = i["archivos"]
            d = json.load(open(os.path.join(self.sal, "hechos", f)))
            self.assertFalse(set(d) & set(vistos)); vistos.update(d)
            if self.herr:
                self.orden("comprobar", self.orig, self.sal); self.assertEqual(self.rc, 0)
            shutil.copy(os.path.join(self.sal, "hechos", f), h)
        self.assertEqual(len(vistos), self.n - 1)
        self.assertEqual(self.orden("preparar", self.orig, self.sal, "pequeno", "4")["hay"], "no")

    def test_la_comprobacion_falla(self):
        if not self.herr:
            self.skipTest("PB_HERRAMIENTAS")
        self.origen["Hola {n}"] = ["x"]; self.guarda()
        json.dump({"Hola {n}": "أهلًا {otro}"}, open(os.path.join(self.aqui, "datos", "b.json"), "w"))
        self.orden("preparar", self.orig, self.sal, "grande", "0")
        d = self.orden("comprobar", self.orig, self.sal)
        self.assertEqual(self.rc, 1); self.assertIn("مراجعة", d["parada"])


if __name__ == "__main__":
    unittest.main()
