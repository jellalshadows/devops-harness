import inspect, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import routing

class TestRouting(unittest.TestCase):
    def setUp(self):
        self.router = routing.Router()

    def test_sin_modelo_validacion(self):
        for kind in ("validación", "lint", "tests", "comprobación"):
            d = self.router.decide(kind=kind)
            self.assertEqual(d.model, "sin_modelo", kind)
            self.assertEqual(d.effort, "ninguno")

    def test_luna_bajo_mecanico_y_resumenes(self):
        for kind in ("mecánico", "resúmenes", "resumir", "formato"):
            d = self.router.decide(kind=kind)
            self.assertEqual((d.model, d.effort), ("luna", "bajo"), kind)

    def test_luna_diario_por_defecto(self):
        # Astra de diario quemaría el plan: Luna salvo que la tarea exija.
        for kind in ("diario", "código", "helm", "terraform", "documentación"):
            d = self.router.decide(kind=kind)
            self.assertEqual((d.model, d.effort), ("luna", "bajo"), kind)
        d=self.router.decide(kind="terraform", complexity="compleja"); self.assertEqual((d.model,d.effort), ("astra","medio"))

    def test_astra_medio_diseno_terraform_complejo_incidentes_verificador(self):
        for kind in ("diseño", "terraform complejo", "incidente", "verificador"):
            d = self.router.decide(kind=kind)
            self.assertEqual((d.model, d.effort), ("astra", "medio"), kind)

    def test_astra_maximo_solo_atasco_o_arquitectura_con_marca_manual(self):
        for kind in ("atasco", "arquitectura"):
            sin_marca = self.router.decide(kind=kind)
            self.assertEqual((sin_marca.model, sin_marca.effort), ("astra", "medio"), kind)
            self.assertTrue(sin_marca.needs_manual_mark)
            con_marca = self.router.decide(kind=kind, manual_mark=True)
            self.assertEqual((con_marca.model, con_marca.effort), ("astra", "máximo"))
        # Marca manual en tarea normal no compra esfuerzo máximo.
        d=self.router.decide(kind="diario", manual_mark=True); self.assertEqual((d.model,d.effort), ("luna","bajo"))

    def test_escalado_tras_dos_fallos_de_verificacion(self):
        d=self.router.decide(kind="diario", verification_failures=1); self.assertEqual(d.model, "luna")
        d = self.router.decide(kind="diario", verification_failures=2)
        self.assertEqual((d.model, d.effort), ("astra", "medio"))
        self.assertTrue(d.escalated)
        d=self.router.decide(kind="mecánico", verification_failures=2); self.assertEqual((d.model,d.effort), ("astra","medio"))
        # 2 fallos en astra medio = atasco comprobado: escala un nivel sin marca.
        d=self.router.decide(kind="incidente", verification_failures=2); self.assertEqual((d.model,d.effort), ("astra","alto"))
        # Nunca por encima de máximo.
        self.assertEqual(self.router.decide(kind="arquitectura", manual_mark=True,
                                            verification_failures=9).model, "astra")

    def test_adrian_nunca_elige_modelo(self):
        self.assertNotIn("model", inspect.signature(self.router.decide).parameters)
        self.assertNotIn("modelo", inspect.signature(self.router.decide).parameters)
        with self.assertRaises(ValueError):
            self.router.decide({"kind": "diario", "modelo": "astra"})
        d = self.router.decide({"tipo": "incidente", "fallos_verificacion": 0})
        self.assertEqual((d.model,d.effort), ("astra","medio"))

    def test_config_reutilizable(self):
        router = routing.Router({"escalate_after": 3, "kinds": {"diario": "luna"}})
        self.assertEqual(router.decide(kind="diario").model, "luna")
        self.assertEqual(router.decide(kind="diario", verification_failures=2).model, "luna")
        d=router.decide(kind="diario", verification_failures=3); self.assertEqual((d.model,d.effort), ("astra","medio"))
        # La config por defecto no queda contaminada.
        self.assertEqual(routing.Router().decide(kind="diario").model, "luna")
        with self.assertRaises(ValueError):
            routing.Router({"kinds": {"diario": "inventado"}})

if __name__ == "__main__":
    unittest.main()
