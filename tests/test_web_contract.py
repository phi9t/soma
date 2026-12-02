import pathlib, unittest, json
ROOT=pathlib.Path(__file__).parents[1]
class WebContractTests(unittest.TestCase):
    def test_no_extension_permissions(self):
        m=json.loads((ROOT/"chrome/manifest.json").read_text())
        self.assertEqual(m["manifest_version"],3)
        self.assertNotIn("host_permissions",m)
        self.assertNotIn("permissions",m)
        self.assertNotIn("background",m)
    def test_worker_type(self):
        self.assertIn('type:"module"',(ROOT/"web/app.js").read_text())
        self.assertIn('import { loadPyodide }',(ROOT/"web/kernel-worker.js").read_text())
    def test_pages_workflow(self):
        s=(ROOT/".github/workflows/pages.yml").read_text()
        self.assertIn("tests/browser.py",s)
        self.assertIn("actions/deploy-pages@",s)

