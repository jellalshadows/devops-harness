import inspect, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import routing

class TestRouting(unittest.TestCase):
    def setUp(self):
        self.router = routing.Router()

    def check(self, kind, model, effort, **kw):
        d = self.router.decide(kind=kind, **kw)
        self.assertEqual((d.model, d.effort), (model, effort), kind)
        return d

    def test_sin_modelo_validacion(self):
        for kind in ("validación", "lint", "tests", "comprobación"):
            self.check(kind, "sin_modelo", "ninguno")

    def test_luna_bajo_mecanico_y_resumenes(self):
        for kind in ("mecánico", "resúmenes", "resumir", "formato"):
            self.check(kind, "luna", "bajo")

    def test_luna_medio_diario_por_defecto(self):
        # Astra de diario quemaría el plan: Luna medio salvo exigencia.
        for kind in ("diario", "código", "helm", "terraform", "documentación"):
            self.check(kind, "luna", "medio")
        # Complejidad sube un nivel de effort, no salta de modelo.
        self.check("terraform", "luna", "alto", complexity="compleja")

    def test_luna_alto_codigo_complejo_y_revision(self):
        self.check("código complejo", "luna", "alto")
        self.check("revisión", "luna", "alto")

    def test_astra_por_exigencia(self):
        self.check("terraform complejo", "astra", "bajo")
        self.check("diseño", "astra", "medio")
        self.check("incidente", "astra", "medio")
        self.check("verificador", "astra", "alto")

    def test_astra_maximo_solo_atasco_o_arquitectura_con_marca(self):
        for kind in ("atasco", "arquitectura"):
            d = self.check(kind, "astra", "alto")
            self.assertTrue(d.needs_manual_mark)
            self.check(kind, "astra", "máximo", manual_mark=True)
        self.check("diario", "luna", "medio", manual_mark=True)

    def test_escalado_un_nivel_por_fallo_modelo_tras_dos(self):
        # 1 fallo: sube effort dentro de Luna, no cambia de modelo.
        self.check("diario", "luna", "alto", verification_failures=1)
        self.check("mecánico", "luna", "medio", verification_failures=1)
        # 2 fallos: cruza a Astra bajo.
        d = self.check("diario", "astra", "bajo", verification_failures=2)
        self.assertTrue(d.escalated)
        self.check("diario", "astra", "medio", verification_failures=3)
        # En Astra, un nivel por fallo.
        self.check("incidente", "astra", "alto", verification_failures=1)
        # Nunca por encima de máximo; validación no escala a modelo.
        self.check("arquitectura", "astra", "máximo",
                   manual_mark=True, verification_failures=9)
        self.check("lint", "sin_modelo", "ninguno", verification_failures=5)

    def test_adrian_nunca_elige_modelo(self):
        self.assertNotIn("model", inspect.signature(self.router.decide).parameters)
        with self.assertRaises(ValueError):
            self.router.decide({"kind": "diario", "modelo": "astra"})
        d = self.router.decide({"tipo": "incidente", "fallos_verificacion": 0})
        self.assertEqual((d.model, d.effort), ("astra", "medio"))

    def test_config_reutilizable(self):
        router = routing.Router({"kinds": {"diario": "luna_bajo"}})
        self.assertEqual(router.decide(kind="diario").effort, "bajo")
        self.assertEqual(routing.Router().decide(kind="diario").effort, "medio")
        with self.assertRaises(ValueError):
            routing.Router({"kinds": {"diario": "inventado"}})

if __name__ == "__main__":
    unittest.main()
