import sys, unittest
from dataclasses import fields
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import prs

FIXTURES = [
    {"number": 7, "repo": "adrian/charts", "title": "alias en umbrella",
     "tarea": "t3", "proyecto": "chart-base", "sesion": "s-2026-12-30",
     "tema": "alias", "branch": "alias-umbrella",
     "checks": [{"name": "helm lint", "status": "completed", "conclusion": "success"}],
     "diff": "+++ b/Chart.yaml\n+alias: web\n",
     "render_diff": "+ kind: Deployment\n"},
    {"number": 8, "repo": "adrian/charts", "title": "roto",
     "tarea": "t4", "proyecto": "chart-base", "sesion": "s-2026-12-30",
     "tema": "alias",
     "checks": [{"name": "helm lint", "status": "completed", "conclusion": "failure"}],
     "diff": "+++ b/Chart.yaml\n+roto: true\n", "render_diff": ""},
]

class TestPRs(unittest.TestCase):
    def setUp(self):
        self.gh = prs.FakeGhClient(FIXTURES)
        self.panel = prs.PRPanel(self.gh)

    def test_modelo_datos_y_gh_falso_registra_llamadas(self):
        lista = self.panel.list("adrian/charts")
        self.assertEqual([p.number for p in lista], [7, 8])
        pr = self.panel.detail(("adrian/charts", 7))
        self.assertEqual((pr.repo, pr.tarea, pr.proyecto, pr.sesion),
                         ("adrian/charts", "t3", "chart-base", "s-2026-12-30"))
        self.assertEqual(self.gh.checks("adrian/charts", 7)[0].state, "success")
        self.assertIn("alias", self.gh.diff("adrian/charts", 7))
        self.assertIn("Deployment", self.gh.render_diff("adrian/charts", 7))
        self.gh.run(["pr", "request-changes", "adrian/charts", "7", "falta test"])
        self.assertEqual(self.gh.view_pr("adrian/charts", 7).state, "changes_requested")
        ops = [c["op"] for c in self.gh.calls]
        self.assertEqual(ops[:5], ["list", "view", "checks", "diff", "render_diff"])
        self.assertIn("request_changes", ops)

    def test_sin_ok_no_hay_approve_ni_merge(self):
        for ok in (None, False, {"by": "otro"}, "sí"):
            with self.assertRaises(prs.SinOKError):
                self.panel.approve_and_merge(("adrian/charts", 7), ok_adrian=ok)
            with self.assertRaises(prs.SinOKError):
                self.panel.approve(("adrian/charts", 7), ok_adrian=ok)
            with self.assertRaises(prs.SinOKError):
                self.panel.merge(("adrian/charts", 7), ok_adrian=ok)
        ops = [c["op"] for c in self.gh.calls]
        self.assertNotIn("approve", ops)
        self.assertNotIn("merge", ops)

    def test_un_ok_cubre_la_cadena_hasta_merge(self):
        resultado = self.panel.approve_and_merge(
            ("adrian/charts", 7), ok_adrian={"by": "Adrián", "at": "2026-12-30T12:00:00+01:00"})
        self.assertTrue(resultado["approved"] and resultado["merged"])
        ops = [c["op"] for c in self.gh.calls]
        self.assertEqual(ops.count("approve"), 1)
        self.assertEqual(ops.count("merge"), 1)
        self.assertLess(ops.index("approve"), ops.index("merge"))
        self.assertEqual(self.gh.view_pr("adrian/charts", 7).state, "merged")

    def test_checks_en_rojo_bloquean_aunque_haya_ok(self):
        with self.assertRaises(prs.ChecksEnRojo):
            self.panel.approve_and_merge(("adrian/charts", 8), ok_adrian=True)
        ops = [c["op"] for c in self.gh.calls]
        self.assertNotIn("approve", ops)
        self.assertNotIn("merge", ops)

    def test_acumulacion_por_tema_un_pr_un_tema_y_umbral(self):
        acc = prs.ChangeAccumulator(min_lines=20)
        acc.add({"tema": "alias", "description": "alias web", "files": ["Chart.yaml"],
                 "added": 6, "deleted": 0})
        acc.add(prs.Change(tema="alias", description="alias api",
                           files=["values.yaml"], added=16, deleted=2))
        acc.add(prs.Change(tema="docs", description="typo", files=["README.md"], added=1))
        self.assertEqual(acc.ready_topics(), ["alias"])
        with self.assertRaises(prs.Microcambio):  # docs: 1 línea < umbral 20
            acc.create_draft("docs")
        draft = acc.create_draft("alias")
        self.assertEqual((draft.tema, draft.lines), ("alias", 24))
        self.assertEqual(draft.files, ["Chart.yaml", "values.yaml"])
        self.assertEqual(list(acc.pending_by_topic()), ["docs"])  # alias consumido
        with self.assertRaises(prs.TemasMezclados):
            acc.propose([prs.Change(tema="alias", added=30),
                         prs.Change(tema="docs", added=30)])
        # Umbral configurable: con 1, el typo ya merece PR.
        self.assertEqual(prs.ChangeAccumulator(min_lines=1).propose(
            [prs.Change(tema="docs", added=1)]).lines, 1)

    def test_revisor_a_ciegas_solo_ve_diff_render_checks_memoria(self):
        self.assertEqual([f.name for f in fields(prs.ReviewBundle)],
                         ["diff", "render_diff", "checks", "memoria"])
        pr = self.panel.detail(("adrian/charts", 7))
        bundle = prs.ReviewBundle.from_pr(pr, memoria=["alias decidido el 30-12"])
        self.assertFalse(hasattr(bundle, "sesion"))
        veredicto = prs.BlindReviewer().review(bundle)
        self.assertEqual(veredicto.color, "verde")
        self.assertEqual(veredicto.findings, [])
        self.assertTrue(any("helm lint" in e for e in veredicto.evidence))

    def test_revisor_veredictos_con_hallazgos_y_evidencia(self):
        reviewer = prs.BlindReviewer()
        rojo = reviewer.review(prs.ReviewBundle(
            diff="+++ b/values.yaml\n+password: hunter2\n",
            checks=[{"name": "lint", "conclusion": "failure"}]))
        self.assertEqual(rojo.color, "rojo")
        self.assertTrue(all(f.evidence for f in rojo.findings))
        ambar = reviewer.review(prs.ReviewBundle(
            diff="+++ b/x.yaml\n+# TODO afinar\n",
            render_diff="Plan: 1 to add, 0 to change, 1 to destroy.\n",
            checks=[{"name": "lint", "status": "in_progress", "conclusion": ""}]))
        self.assertEqual(ambar.color, "ámbar")
        self.assertGreaterEqual(len(ambar.hallazgos), 3)
        prohibido = reviewer.review(prs.ReviewBundle(
            diff="+++ b/prod.yaml\n+replicas: 9\n",
            checks=[{"name": "lint", "conclusion": "success"}],
            memoria=["prohibido: prod.yaml sin OK"]))
        self.assertEqual(prohibido.color, "rojo")

    def test_revisor_nunca_aprueba_ni_mergea(self):
        reviewer = prs.BlindReviewer()
        self.assertFalse(hasattr(reviewer, "approve"))
        self.assertFalse(hasattr(reviewer, "merge"))
        self.assertFalse(hasattr(reviewer, "client"))
        antes = list(self.gh.calls)
        reviewer.review(self.panel.detail(("adrian/charts", 7)))
        nuevas = [c["op"] for c in self.gh.calls[len(antes):]]
        self.assertNotIn("approve", nuevas)
        self.assertNotIn("merge", nuevas)

if __name__ == "__main__":
    unittest.main()
