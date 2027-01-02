import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import quota

# Forma real de account/rateLimits/read (v2/account.rs, camelCase).
RESPUESTA = {
    "rateLimits": {
        "limitId": "codex", "planType": "plus",
        "primary": {"usedPercent": 30, "windowDurationMins": 300,
                    "resetsAt": 1893456000},
        "secondary": {"usedPercent": 85, "windowDurationMins": 10080,
                      "resetsAt": 1893974400},
        "credits": {"hasCredits": True, "unlimited": False, "balance": "12.5"},
        "rateLimitReachedType": None,
    },
    "rateLimitsByLimitId": {},
}

class TestSnapshot(unittest.TestCase):
    def test_parse_respuesta_real_y_restante(self):
        snap = quota.parse_snapshot(RESPUESTA)
        self.assertEqual(snap["plan"], "plus")
        self.assertEqual([v["nombre"] for v in snap["ventanas"]], ["5 h", "semanal"])
        self.assertEqual(snap["restante_min_pct"], 15)
        texto = "\n".join(quota.format_estado(snap))
        self.assertIn("Plan: plus", texto)
        self.assertIn("queda 70%", texto)
        self.assertIn("queda 15%", texto)
        self.assertIn("Créditos: 12.5", texto)

    def test_parse_snake_case_y_snapshot_suelto(self):
        snap = quota.parse_snapshot(
            {"plan_type": "plus",
             "primary": {"used_percent": 10.4, "window_minutes": 300,
                         "resets_at": None}})
        self.assertEqual(snap["ventanas"][0]["restante_pct"], 89.6)

    def test_sin_ventanas_no_hay_cuota(self):
        for data in (None, {}, {"rateLimits": {"planType": "plus"}}, "x"):
            self.assertIsNone(quota.parse_snapshot(data))

class TestAvisoAstra(unittest.TestCase):
    def test_luna_no_avisa(self):
        self.assertEqual(quota.aviso_antes_de_astra("luna"), (None, False))
        self.assertEqual(quota.aviso_antes_de_astra("sin_modelo"), (None, False))

    def test_astra_con_cuota_baja_aviso_fuerte(self):
        snap = quota.parse_snapshot(RESPUESTA)  # queda 15% semanal
        aviso, fuerte = quota.aviso_antes_de_astra("astra", snapshot=snap)
        self.assertTrue(fuerte)
        self.assertIn("15%", aviso)

    def test_astra_con_cuota_holgada_solo_informa(self):
        snap = quota.parse_snapshot({"primary": {"usedPercent": 10,
                                                  "windowDurationMins": 300}})
        aviso, fuerte = quota.aviso_antes_de_astra("astra", snapshot=snap)
        self.assertFalse(fuerte)
        self.assertIn("90%", aviso)

    def test_limite_alcanzado_aviso_fuerte(self):
        snap = quota.parse_snapshot(
            {"primary": {"usedPercent": 100, "windowDurationMins": 300},
             "rateLimitReachedType": "rate_limit_reached"})
        aviso, fuerte = quota.aviso_antes_de_astra("astra", snapshot=snap)
        self.assertTrue(fuerte)
        self.assertIn("límite", aviso)

class TestContador(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "astra-usage.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_persiste_y_avisa_al_superar_umbral(self):
        c = quota.ContadorAstra(self.path, max_llamadas=2, max_tokens=1000)
        self.assertFalse(c.registrar(tokens_est=100)["sobre_umbral"])
        e = quota.ContadorAstra(self.path, max_llamadas=2,
                                max_tokens=1000).registrar(tokens_est=50)
        self.assertEqual((e["llamadas"], e["tokens_est"]), (2, 150))
        self.assertTrue(e["sobre_umbral"])
        aviso, fuerte = quota.aviso_antes_de_astra("astra", contador=c)
        self.assertTrue(fuerte)
        self.assertIn("UMBRAL SUPERADO", aviso)

    def test_umbral_por_tokens_y_reinicio(self):
        c = quota.ContadorAstra(self.path, max_llamadas=99, max_tokens=10)
        self.assertTrue(c.registrar(tokens_est=10)["sobre_umbral"])
        e = c.reiniciar()
        self.assertEqual((e["llamadas"], e["tokens_est"]), (0, 0))
        self.assertFalse(e["sobre_umbral"])

    def test_corrupto_no_rompe_y_parte_de_cero(self):
        self.path.write_text("{no json", encoding="utf-8")
        c = quota.ContadorAstra(self.path)
        self.assertTrue(c.estado()["corrupto"])
        self.assertEqual(c.registrar()["llamadas"], 1)

    def test_umbrales_por_env(self):
        with mock.patch.dict(os.environ,
                             {"CODEX_HARNESS_ASTRA_MAX_LLAMADAS": "3"}):
            self.assertEqual(quota.ContadorAstra(self.path).max_llamadas, 3)

    def test_estimar_tokens(self):
        self.assertEqual(quota.estimar_tokens(""), 0)
        self.assertEqual(quota.estimar_tokens("a" * 41), 11)

class TestCli(unittest.TestCase):
    def test_estado_y_antes_con_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "snap.json"
            f.write_text(json.dumps(RESPUESTA), encoding="utf-8")
            self.assertEqual(quota.main(["estado", "--snapshot", str(f)]), 0)
            # Queda 15% <= umbral 20: aviso fuerte, exit 2.
            self.assertEqual(quota.main(
                ["antes", "--modelo", "astra", "--snapshot", str(f)]), 2)
            self.assertEqual(quota.main(
                ["antes", "--modelo", "luna", "--snapshot", str(f)]), 0)

    def test_registrar_y_estado_sin_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"CODEX_HARNESS_HOME": d}):
                self.assertEqual(quota.main(["registrar", "--tokens", "10"]), 0)
                self.assertEqual(quota.main(["estado"]), 0)
                self.assertEqual(quota.main(["reiniciar"]), 0)

if __name__ == "__main__":
    unittest.main()
