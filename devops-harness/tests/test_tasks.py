import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tasks

class TestTasks(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = Path(self.td.name) / "tasks.json"
        self.book = tasks.TaskBook(self.path)
    def tearDown(self):
        self.td.cleanup()

    def test_hecho_exige_evidencia_comando_y_salida(self):
        t = self.book.add("chart base")
        self.book.start(t["id"])
        for mala in (None, {}, {"comando": "helm lint", "salida": ""},
                     {"comando": " ", "salida": "ok"}, ("helm lint", "")):
            with self.assertRaises(tasks.LibroError):
                self.book.complete(t["id"], mala)
        self.assertEqual(self.book.get(t["id"])["state"], "en_curso")
        done = self.book.complete(t["id"], tasks.evidencia("helm lint .", "1 chart(s) linted, 0 failed"))
        self.assertEqual(done["state"], "hecho_comprobado")
        self.assertEqual(done["evidence"]["comando"], "helm lint .")
        with self.assertRaises(tasks.LibroError):  # hecho no se reescribe
            self.book.complete(t["id"], ("true", "ok"))

    def test_aplazar_exige_ok_registrado(self):
        t = self.book.add("panel PRs")
        with self.assertRaises(tasks.LibroError):
            self.book.defer(t["id"], reason="fase 2")
        self.assertEqual(self.book.get(t["id"])["state"], "pendiente")
        aplazada = self.book.defer(t["id"], ok_by="Adrián", ok_at="2026-12-30T12:00:00+01:00",
                                   reason="fase acordada", phase="2")
        self.assertEqual(aplazada["state"], "aplazado_acordado")
        self.assertEqual(aplazada["deferral"]["ok_by"], "Adrián")
        self.assertEqual(aplazada["deferral"]["ok_at"], "2026-12-30T12:00:00+01:00")

    def test_hipotesis_no_se_menciona_como_confirmada_sin_comprobar(self):
        h = self.book.register_hypothesis("el alias rompe el render")
        self.assertIn("sin comprobar", self.book.mention_hypothesis(h["id"]))
        with self.assertRaises(tasks.LibroError):
            self.book.mention_hypothesis(h["id"], as_verdict="confirmada")
        with self.assertRaises(tasks.LibroError):  # comprobar también exige evidencia
            self.book.check_hypothesis(h["id"], "descartada", {"comando": "helm template .", "salida": ""})
        self.book.check_hypothesis(h["id"], "descartada",
                                   ("helm template .", "alias renderiza ok"))
        self.assertIn("descartada", self.book.mention_hypothesis(h["id"], as_verdict="descartada"))
        with self.assertRaises(tasks.LibroError):
            self.book.mention_hypothesis(h["id"], as_verdict="confirmada")

    def test_cierre_devuelve_flecos_y_no_cierra_limpio_sin_ensenar(self):
        a = self.book.add("abierta")
        b = self.book.add("bloqueada")
        self.book.block(b["id"], "falta acceso")
        self.book.register_hypothesis("sin comprobar")
        with self.assertRaises(tasks.FlecosSinEnsenar) as ctx:
            self.book.close_session()
        flecos = ctx.exception.flecos
        self.assertEqual([t["id"] for t in flecos["abiertas"]], [a["id"]])
        self.assertEqual([t["id"] for t in flecos["bloqueadas"]], [b["id"]])
        self.assertEqual(len(flecos["hipotesis_sin_comprobar"]), 1)
        cierre = self.book.close_session(flecos_ensenados=True)
        self.assertTrue(cierre["cerrada"])
        self.assertFalse(cierre["limpio"])  # enseñados, pero no fingimos limpieza

    def test_cierre_limpio_sin_flecos_y_aplazada_acordada_no_bloquea(self):
        t = self.book.add("hecha")
        self.book.complete(t["id"], ("python3 -m unittest", "OK"))
        f = self.book.add("fase 2")
        self.book.defer(f["id"], ok_by="Adrián", phase="2")
        cierre = self.book.close_session()
        self.assertTrue(cierre["limpio"])
        self.assertEqual(len(cierre["flecos"]["aplazadas_acordadas"]), 1)

    def test_persistencia_json_en_carpeta_del_harness(self):
        t = self.book.add("persistente")
        self.book.complete(t["id"], ("echo ok", "ok"))
        reabierto = tasks.TaskBook(self.path)
        self.assertEqual(reabierto.get(t["id"])["state"], "hecho_comprobado")
        json.loads(self.path.read_text(encoding="utf-8"))  # JSON válido

    def test_estados_y_transiciones(self):
        t = self.book.add("x")
        self.assertEqual(self.book.list("pendiente")[0]["id"], t["id"])
        with self.assertRaises(tasks.LibroError):
            self.book.block(t["id"], "")  # bloqueo sin motivo
        self.book.block(t["id"], "esperando")
        self.assertEqual(self.book.start(t["id"])["state"], "en_curso")

if __name__ == "__main__":
    unittest.main()
