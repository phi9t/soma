"""Drive the real trace callbacks synchronously, as the Wasm mailbox does."""
import asyncio
import pathlib
import sys
import unittest
import weakref

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "web"))
from kernel import Lab
from soma_debugger import Debugger


class Driver:
    def __init__(self, lab, at_stop, **options):
        self.events = []
        self.at_stop = at_stop
        self.seq = 0
        self.commands = None
        self.reply = None
        self.pause = False
        self.debugger = Debugger(lab, options, self.emit, self.receive, lambda: self.pause)

    def emit(self, message):
        self.events.append(message)
        if message.get("event") == "stopped":
            self.stop = message["body"]
            self.commands = self.at_stop(self.stop)
            self.reply = None
        elif message.get("type") == "debug-response":
            self.reply = message

    def receive(self):
        command, args = self.commands.send(self.reply)
        self.seq += 1
        return dict(command=command, arguments=args, seq=self.seq,
                    stopId=args.pop("overrideStop", self.stop["stopId"]))


class DebuggerTests(unittest.TestCase):
    def setUp(self):
        self.lab = Lab()
        self.file = "/home/user/attention.py"

    def run_debug(self, driver, code, first=1, rev="rev1", file=None):
        return asyncio.run(self.lab.run_async(code, file or self.file, first, rev, driver.debugger))

    def test_nested_steps_live_evaluation_and_stale_handles(self):
        stops = []
        handle = []
        def commands(body):
            stops.append((body["reason"], body["frames"][0]["line"]))
            frame = body["frames"][0]["id"]
            if len(stops) == 1:
                yield "stepIn", {}
            elif len(stops) == 2:
                resp = yield "scopes", {"frameId": frame}
                scope = resp["body"]["scopes"][0]["variablesReference"]
                variables = (yield "variables", {"variablesReference": scope})["body"]["variables"]
                row, = [r for r in variables if r["name"] == "q"]
                self.assertEqual(row["type"], "ndarray")
                handle.append(row["variablesReference"])
                check = yield "evaluate", {"frameId": frame, "expression": "np.isfinite(q).all()"}
                self.assertEqual(check["body"]["result"], "True")
                check = yield "evaluate", {"frameId": frame, "expression": "q.max()"}
                self.assertEqual(check["body"]["result"], "2")
                ev = yield "evaluate", {"frameId": frame, "expression": "q.__setitem__(0, 11)"}
                self.assertTrue(ev["success"])
                yield "next", {}
            elif len(stops) == 3:
                response = yield "variables", {"variablesReference": handle[0]}
                self.assertFalse(response["success"])
                response = yield "continue", {"overrideStop": body["stopId"]-1}
                self.assertFalse(response["success"])
                yield "stepOut", {}
            else:
                yield "continue", {}
        d = Driver(self.lab, commands, breakpoints=[{"line": 5}], stopOnEntry=False)
        result = self.run_debug(d, "def add(q):\n    n = int(q.sum())\n    return n+1\nq = np.arange(3)\nanswer = add(q)\nanswer")
        self.assertIsNone(result["error"], result)
        self.assertEqual(result["result"], "15")
        self.assertEqual(stops, [("breakpoint",5), ("step",2), ("step",3), ("step",6)])
        self.assertEqual(self.lab.ns["q"].tolist(), [11,1,2])

    def test_nonexecutable_conditional_recursion_and_revision(self):
        # Keep an old function alive after editing its file at the same lines.
        first = "def recurse(n):\n    return 0 if n == 0 else recurse(n-1)\n# comment line"
        asyncio.run(self.lab.run_async(first, self.file, 1, "old"))
        stops = []
        def commands(body):
            top = body["frames"][0]
            stops.append((top["line"], len(body["frames"]), top["revision"]))
            self.assertEqual((yield "evaluate", {"frameId": top["id"], "expression":"n"})["body"]["result"],"1")
            src = (yield "source", {"frameId":top["id"]})["body"]["content"]
            self.assertEqual(src, first)
            yield "continue", {}
        points = [{"file":self.file, "revision":"old", "line":2, "condition":"n == 1"},
                  {"file":self.file, "revision":"old", "line":3},
                  {"file":self.file, "revision":"new", "line":2}]
        d = Driver(self.lab, commands, stopOnEntry=False, breakpoints=points)
        result = self.run_debug(d, "recurse(3)", rev="call", file="<debug-call>")
        self.assertIsNone(result["error"], result)
        self.assertEqual(stops,[(2,3,"old")])
        bp = [r for e in d.events if e.get("event")=="breakpoints" for r in e["body"]["breakpoints"]]
        self.assertEqual([r["verified"] for r in bp], [True,False,False])

    def test_pause_await_region_and_terminate(self):
        stops = []
        def commands(body):
            stops.append(body["frames"][0]["line"])
            if len(stops) == 1:
                yield "next", {}
            else:
                yield "terminate", {}
        d = Driver(self.lab, commands)
        result = self.run_debug(d, "    await __import__('asyncio').sleep(0)\n    late = 9", first=42)
        self.assertEqual(result["debugOutcome"],"aborted")
        self.assertEqual(stops,[42,43])
        self.assertNotIn("late",self.lab.ns)
        self.assertIsNone(sys.gettrace())
        self.assertEqual(self.lab.run("3+4")["result"],"7")

    def test_post_mortem_of_unwound_function(self):
        result = self.lab.run("def boom(x):\n    raise ValueError(x)\nboom(42)", self.file)
        self.assertTrue(result["hasTraceback"])
        def commands(body):
            top, parent = body["frames"]
            self.assertEqual((top["name"], top["line"], parent["line"]),("boom",2,3))
            ev = yield "evaluate", {"frameId":top["id"],"expression":"x"}
            self.assertEqual(ev["body"]["result"], "42")
            self.assertFalse((yield "stepIn", {})["success"])
            yield "continue", {}
        result = self.lab.post_mortem(Driver(self.lab, commands).debugger)
        self.assertFalse(result["hasTraceback"])
        self.assertIsNone(self.lab.last_trace)

    def test_bad_condition_and_watch_preserve_run(self):
        def commands(body):
            self.assertIn("ZeroDivisionError",body["description"])
            self.assertFalse((yield "evaluate", {"frameId":body["frames"][0]["id"],
                                                "expression": "unknown"})["success"])
            yield "continue", {}
        d = Driver(self.lab, commands, stopOnEntry=False, breakpoints=[{"line":2,"condition":"1 / 0"}])
        result = self.run_debug(d, "n=6\nn * 7")
        self.assertEqual(result["result"],"42")

    def test_inferred_revision_and_breakpoint_replacement(self):
        code = "a = 1\na = 2\na = 3"
        stops = []
        def commands(body):
            import hashlib
            frame = body["frames"][0]
            stops.append(frame["line"])
            self.assertEqual(frame["revision"], hashlib.sha256(code.encode()).hexdigest())
            if frame["line"] == 1:
                result = yield "setBreakpoints", {"file": self.file, "breakpoints": [{"line": 3}]}
                self.assertTrue(result["body"]["breakpoints"][0]["verified"])
            yield "continue", {}
        d = Driver(self.lab, commands, stopOnEntry=False, breakpoints=[{"line": 1}])
        result = self.run_debug(d, code, rev=None)
        self.assertIsNone(result["error"], result)
        self.assertEqual(stops, [1, 3])

    def test_old_code_identity_preserved_and_discarded(self):
        self.lab.run("def f(): return 1",self.file)
        old = self.lab.ns["f"]
        fref = weakref.ref(old.__code__)
        key = id(old.__code__)
        self.lab.run("def f(): return 2",self.file)
        self.assertIsNotNone(fref())
        self.assertIn(key,self.lab.sources.codes)
        del old
        import gc
        gc.collect()
        self.assertNotIn(key,self.lab.sources.codes)


if __name__ == "__main__":
    unittest.main()
