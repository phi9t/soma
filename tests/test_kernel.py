import importlib.util, pathlib, unittest, json
import sys
sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / 'web'))
spec=importlib.util.spec_from_file_location("kernel",pathlib.Path(__file__).parents[1]/"web/kernel.py")
kernel=importlib.util.module_from_spec(spec);spec.loader.exec_module(kernel)
class KernelTests(unittest.TestCase):
    def setUp(self): self.lab=kernel.Lab()
    def test_state(self):
        self.assertIsNone(self.lab.run("a=np.arange(5)")["error"])
        self.assertEqual(self.lab.run("int(a.sum())")["result"],"10")
    def test_recovery(self):
        self.assertIn("ZeroDivisionError",self.lab.run("1/0")["error"])
        self.assertEqual(self.lab.run("2+3")["result"],"5")
    def test_plot(self):
        f=self.lab.run("plot(np.arange(3), np.arange(3)**2)")["figures"][0]
        self.assertEqual(f["data"][0]["y"],[0,1,4])
    def test_heatmap_nonfinite(self):
        result=self.lab.run("heatmap(np.array([[1.,np.nan]]))")
        self.assertEqual(kernel.clean(result)["figures"][0]["data"][0]["z"],[[1.0,None]])
    def test_surface(self):
        r=self.lab.run("surface(np.arange(9).reshape(3,3))")
        self.assertIsNone(r["error"])
        self.assertEqual(r["figures"][0]["data"][0]["type"],"surface")
    def test_scatter3d(self):
        r=self.lab.run("a=np.arange(3); scatter3d(a,a*a,a+1)")
        self.assertEqual(r["figures"][0]["data"][0]["z"],[1,2,3])
    def test_async_state(self):
        r=self.lab.run("import asyncio\nawait asyncio.sleep(0)\na = 5\na")
        self.assertIsNone(r["error"])
        self.assertEqual(r["result"],"5")
        self.assertEqual(self.lab.run("a+1")["result"],"6")
    def test_editor_traceback_preserves_filename_and_line(self):
        import asyncio
        filename = "/home/user/analysis.py"
        asyncio.run(self.lab.run_async("    def fail():\n        return 1 / 0", filename, 17))
        error = self.lab.run("fail()")["error"]
        self.assertIn('File "/home/user/analysis.py", line 18, in fail', error)
        self.assertIn("return 1 / 0", error)

    def test_output(self):
        r=self.lab.run("print('hello'); 3")
        self.assertEqual(r["stdout"],"hello\n");self.assertEqual(r["result"],"3")
if __name__=="__main__": unittest.main()

