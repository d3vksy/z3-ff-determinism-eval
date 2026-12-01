"""Unit tests (stdlib only):  python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ffeval import certify, config, execute, machine, modelcheck, queries, r1cs  # noqa: E402

P = config.PRIME


class QueryTable(unittest.TestCase):
    def test_table(self):
        t = queries.load_query_table()
        self.assertEqual(len(t), 170)
        self.assertEqual(sum(1 for q in t if "B1" in q["tier"]), 132)
        self.assertEqual(sum(1 for q in t if "C1" in q["tier"]), 45)
        self.assertEqual(sum(q["free_output"] for q in t), 6)


class Configurations(unittest.TestCase):
    def test_every_solver_is_known(self):
        solvers = {"z3", "cvc5", "yices"} | set(config.Z3_EXTRA)
        self.assertTrue(all(s in solvers for s, _ in config.CONFIGS.values()))
        self.assertTrue(all(c in config.CONFIGS for c in config.MAIN_CONFIGS + config.ABLATION_CONFIGS + config.SUITE_CONFIGS))


class QueryWriter(unittest.TestCase):
    def test_query_text(self):
        (name, system, _), = [s for s in r1cs.selftest_systems() if s[0] == "selftest_unsat_square"]
        self.assertEqual(list(r1cs.query_lines(system)), [
            "(set-logic QF_FF)",
            "(define-sort F () (_ FiniteField %d))" % P,
            "(declare-const x2 F)", "(declare-const w1_1 F)", "(declare-const w2_1 F)",
            "(assert (= (ff.mul x2 x2) w1_1))", "(assert (= (ff.mul x2 x2) w2_1))",
            "(assert (or (not (= w1_1 w2_1)) false))", "(check-sat)"])


class ModelCheck(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.q = os.path.join(self.dir.name, "q.smt2")
        system = [s for s in r1cs.selftest_systems() if s[0] == "selftest_sat_sqrt"][0][1]
        r1cs.write_query(system, self.q)

    def tearDown(self):
        self.dir.cleanup()

    def model(self, w1, w2):
        return "sat\n(\n(define-fun x2 () F (as ff4 F))\n(define-fun w1_1 () F %s)\n(define-fun w2_1 () F %s)\n)\n" % (w1, w2)

    def test_strict(self):
        ok = self.model("(as ff2 F)", "#f%dm%d" % (P - 2, P))
        self.assertEqual(modelcheck.check_model(self.q, ok), "ok")
        self.assertTrue(modelcheck.check_model(self.q, self.model("(as ff3 F)", "(as ff2 F)")).startswith("invalid"))
        self.assertTrue(modelcheck.check_model(self.q, self.model("(as ff2 F)", "(as ff2 F)")).startswith("invalid"))
        self.assertEqual(modelcheck.check_model(self.q, "sat\n"), "no_model")
        self.assertTrue(modelcheck.check_model(self.q, "sat\n(\n(define-fun x2 () F (as ff4 F))\n)\n").startswith("incomplete"))

    def test_generic_agrees_with_strict(self):
        ok = self.model("(as ff2 F)", "#f%dm%d" % (P - 2, P))
        self.assertEqual(modelcheck.generic_check_model(self.q, ok), "ok")
        self.assertTrue(modelcheck.generic_check_model(self.q, self.model("(as ff3 F)", "(as ff2 F)")).startswith("invalid"))

    def test_generic_let_and_bool(self):
        q = os.path.join(self.dir.name, "g.smt2")
        with open(q, "w") as f:
            f.write("(set-logic QF_FF)\n(define-sort S () (_ FiniteField 7))\n(declare-fun x () S)\n(declare-fun b () Bool)\n"
                    "(assert (let ((y (ff.mul x x))) (let ((z (ff.add y #f1m7))) (and (=> b (= z (as ff3 S))) b))))\n"
                    "(check-sat)\n")
        m = "sat\n(\n(define-fun x () (_ FiniteField 7) #f%dm7)\n(define-fun b () Bool true)\n)\n"
        self.assertEqual(modelcheck.generic_check_model(q, m % 3), "ok")          # 3*3+1 = 10 = 3 mod 7
        self.assertEqual(modelcheck.generic_check_model(q, m % 2), "invalid:assert 1")


class StatusRules(unittest.TestCase):
    def test_classify(self):
        c = execute.classify
        self.assertEqual(c("sat", False, False, True, -9, False), "timeout")
        self.assertEqual(c("", False, True, False, 1, False), "memout")
        self.assertEqual(c("", False, False, False, -6, True), "memout")
        self.assertEqual(c("unsat", True, False, False, 0, False), "unsat")
        self.assertEqual(c("", True, False, False, 1, False), "error")
        self.assertEqual(c("", False, False, False, -11, False), "crash")
        self.assertEqual(c("hello", False, False, False, 0, False), "other")

    def test_memout_inferred(self):
        m = dict(killed_timeout=False, rc=-6, vmhwm_kb=0, vmpeak_kb=8191 * 1024)
        self.assertTrue(execute.memout_inferred(m, 8192))
        self.assertFalse(execute.memout_inferred(dict(m, vmpeak_kb=4000 * 1024), 8192))
        self.assertFalse(execute.memout_inferred(dict(m, killed_timeout=True), 8192))


class Machine(unittest.TestCase):
    def test_auto_jobs(self):
        self.assertEqual(machine.auto_jobs(4, 64 << 30, 8192)[0], 3)       # one core left free
        self.assertEqual(machine.auto_jobs(16, 20 << 30, 8192)[0], 2)      # memory decides
        self.assertEqual(machine.auto_jobs(16, 256 << 30, 8192)[0], config.AUTO_JOBS_CAP)

    def test_rank_cores(self):
        ordered, fast = machine.rank_cores({0: 5000, 2: 5000, 4: 3800})
        self.assertEqual((ordered, fast), ([2, 0, 4], [2, 0]))


class Certificates(unittest.TestCase):
    def test_cert_result(self):
        r = certify.cert_result
        self.assertEqual(r("(ff-certificate ...)", "", "other"), "certificate")
        self.assertEqual(r("(ff-certificate-unavailable budget)", "", "other"), "budget")
        self.assertEqual(r("(ff-certificate-unavailable no-polynomial-refutation)", "", "other"), "no_refutation")
        self.assertEqual(r("", "", "timeout"), "timeout")

    def test_invalid_variants(self):
        cert = ("(ff-certificate\n :version 1\n :modulus 7\n :variables (x )\n :inputs (\n  ((1 0)(6)))\n"
                " :nodes (\n  (input 0)\n  (mul 0 3 ()))\n :root 1)\n")
        v = certify.invalid_variants(cert)
        self.assertEqual(sorted(v), ["changed_input", "scaled_root"])
        self.assertTrue(v["scaled_root"].endswith("  (mul 0 3 ())\n  (mul 1 2 ()))\n :root 2)\n"))
        self.assertIn(":inputs (\n  ((2 0)(6)))", v["changed_input"])


if __name__ == "__main__":
    unittest.main()
