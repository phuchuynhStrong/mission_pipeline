"""Tests for shadow.py. Run from the repo root: python3 -I scripts/shadow_test.py"""
import json, os, subprocess, sys, tempfile, time, unittest

SHADOW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shadow.py")


class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        p = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def stop(self, answer="Continue", station="precheck", created="2027-01-02T10:00:00+07:00", page=None, **more):
        self.n += 1
        iid = f"i{self.n:04d}"
        item = {"id": iid, "created": created, "station": station, "mission": {"repo_slug": "app", "id": "m1", "title": "T"}, "question": "Q?",
                "options": ["Continue", "Fix"], "status": "answered", "answer": {"text": answer}, "detail_path": "/x/page.html", **more}
        if page:
            self.write(f"escalations/{iid}.snapshot", page)
            item["detail_snapshot"] = {"file": f"{iid}.snapshot"}
        self.write(f"escalations/{iid}.json", json.dumps(item))

    def run_it(self, *args, code=0):
        r = subprocess.run([sys.executable, "-I", SHADOW, *args], capture_output=True, text=True, env={**os.environ, "PIPELINE_HOME": self.home})
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return json.loads(r.stdout) if code == 0 else r.stderr

    def collect(self):
        return self.run_it("collect", "--since", "2027-01-01T00:00:00+07:00")

    def run_again(self):
        time.sleep(1.1)  # the folder name has seconds
        return self.collect()["folder"]

    def answers(self, folder, fn, name="part-1.jsonl"):
        with open(os.path.join(folder, "key.json")) as f:
            key = json.load(f)
        with open(os.path.join(folder, "answers", name), "w") as f:
            f.writelines(json.dumps({"case": k["case"], "solo": True, "confidence": "high", "reason": "r", **fn(k)}) + "\n" for k in key)
        return key

    def test_only_new_stops_that_he_answered_first(self):
        self.stop()
        self.stop(created="2026-12-31T10:00:00+07:00")
        self.stop(status="closed", resolved_by="advisor")
        self.stop(question="[Advisor escalated: no proof] Q?")
        self.stop(question="4 of 36 failed. The advisor recommends Fix.")
        self.stop(status="open", answer=None)
        out = self.collect()
        self.assertEqual(out["cases"], 1)
        self.assertEqual(out["skipped"], {"older than the profile": 1, "the advisor spoke first": 3, "no answer on the card": 1})
        self.assertIn("no answered stop", self.run_it("collect", "--since", "2028-01-01T00:00:00+07:00", code=3))

    def test_the_cases_and_the_briefs_hide_his_words(self):
        self.write("files/app/m1/mission.md", "State: x · Project: Alpha · Written by: y\n")
        self.stop(answer="SECRET one", thread=[{"role": "user", "text": "SECRET two"}],
                  page="<style>a{}</style><p>Page <b>text</b></p><img src='data:image/png;base64,AAAA'>")
        folder = self.collect()["folder"]
        seen = ""
        for d, _, names in os.walk(folder):
            for n in names:
                if n != "key.json":
                    with open(os.path.join(d, n)) as f:
                        seen += f.read()
        self.assertNotIn("SECRET", seen)
        self.assertNotIn("key.json", seen)
        self.assertIn("Page text", seen)
        self.assertIn("Project: Alpha", seen)
        self.write("files/app/m1/mission.md", "Project: Alpha\n\n## Situation: x\n\nProject: Alpha\n\n> As on the web\n\n## Words of the owner\n\nHIDDEN\n")
        with open(os.path.join(self.run_again(), "cases", "c001.md")) as f:
            case = f.read()
        self.assertIn("> As on the web", case)
        self.assertNotIn("HIDDEN", case)

    def test_score_counts_agreement_the_simple_rule_and_own_words(self):
        for answer in ("Continue", "Continue", "Fix", "run it again"):
            self.stop(answer=answer)
        folder = self.collect()["folder"]
        key = self.answers(folder, lambda k: {"best_guess": "Continue", "solo": k["answer"] != "Fix"})
        out = self.run_it("score", folder)
        want = {"cases": 3, "agree": 2, "simple_rule": 2, "simple_answer": "Continue", "solo": 2, "solo_right": 2}
        self.assertEqual(out["stations"]["precheck"], want)
        own = [k["case"] for k in key if k["answer"] == "run it again"]
        self.assertEqual([o["case"] for o in out["open"]], own)
        self.write("judged.json", json.dumps({own[0]: False}))
        out = self.run_it("score", folder, "--judged", os.path.join(self.home, "judged.json"))
        self.assertEqual((out["open"], out["stations"]["precheck"]["cases"], out["stations"]["precheck"]["solo_right"]), ([], 4, 2))
        with open(out["page"]) as f:
            self.assertIn("Disagreements (2)", f.read())

    def test_score_refuses_missing_and_double_answers(self):
        self.stop()
        folder = self.collect()["folder"]
        self.assertIn("missing", self.run_it("score", folder, code=3))
        self.answers(folder, lambda k: {"best_guess": "Fix"})
        self.answers(folder, lambda k: {"best_guess": "Fix"}, name="part-2.jsonl")
        self.assertIn("two answers", self.run_it("score", folder, code=3))


if __name__ == "__main__":
    unittest.main()
