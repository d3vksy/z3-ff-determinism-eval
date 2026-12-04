"""Unit tests (stdlib only):  python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ffeval import certify, config, execute, machine, modelcheck, propagate, queries, r1cs  # noqa: E402

P = config.PRIME


class QueryTable(unittest.TestCase):
    def test_table(self):
        t = queries.load_query_table()
        self.assertEqual(len(t), 170)
        self.assertEqual(sum(1 for q in t if "B1" in q["tier"]), 132)
        self.assertEqual(sum(1 for q in t if "C1" in q["tier"]), 45)
        self.assertEqual(sum(q["free_output"] for q in t), 6)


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


class Propagation(unittest.TestCase):
    @staticmethod
    def bits(n, boolean=None, coefs=None):
        """n output bits (wires 1..n) and one input (wire n+1): sum(coef_i*b_i) = in, b_i*(b_i-1) = 0."""
        cons = [[[(i, 1)], [(i, 1), (0, P - 1)], []] for i in (range(1, n + 1) if boolean is None else boolean)]
        coefs = coefs or [1 << i for i in range(n)]
        cons.append([[(i + 1, k) for i, k in enumerate(coefs)] + [(n + 1, P - 1)], [(0, 1)], []])
        return r1cs.tiny_r1cs(n, 1, cons)

    def proved(self, system):
        return propagate.prove(system)["proved"]

    def test_known_answers(self):
        for name, system, expected in r1cs.selftest_systems():
            self.assertEqual(self.proved(system), expected == "unsat", name)

    def test_bit_sum_must_not_wrap(self):
        self.assertTrue(self.proved(self.bits(253)))                       # 2^253 - 1 < p
        self.assertFalse(self.proved(self.bits(254)))                      # 2^254 - 1 >= p: two bit vectors can agree

    def test_bit_rule_conditions(self):
        self.assertFalse(self.proved(self.bits(3, boolean=[1, 3])))        # b2 is not Boolean
        self.assertFalse(self.proved(self.bits(2, coefs=[1, 1])))          # b1 + b2 = in: (1,0) and (0,1)
        self.assertFalse(self.proved(self.bits(2, coefs=[1, 3])))          # not powers of two: outside the rule
        self.assertTrue(self.proved(self.bits(3, coefs=[P - 2, P - 4, P - 8])))   # -2*(b1 + 2*b2 + 4*b3) = in
        self.assertFalse(self.proved(self.bits(2, coefs=[(P + 1) // 2, 1])))      # 1/2 and 1: m*sum is not < p
        idem = [[[(1, 3)], [(1, 5)], [(1, 15)]], [[(2, 1)], [(2, 1)], [(2, 1)]],  # (3b1)*(5b1) = 15b1, b2*b2 = b2
                [[(1, 1), (2, 2), (3, P - 1)], [(0, 1)], []]]                     # b1 + 2*b2 = in
        self.assertTrue(self.proved(r1cs.tiny_r1cs(2, 1, idem)))
        self.assertFalse(self.proved(r1cs.tiny_r1cs(2, 1, idem[1:])))

    def test_linear_rule_conditions(self):
        t = r1cs.tiny_r1cs
        self.assertFalse(self.proved(t(1, 2, [[[(1, 1)], [(2, 1)], [(3, 1)]]])))            # out*in1 = in2
        self.assertFalse(self.proved(t(1, 1, [[[(1, 1)], [(0, 1)], [(1, 1)]]])))            # out*1 = out
        self.assertTrue(self.proved(t(1, 1, [[[(1, 2)], [(0, 3)], [(1, 5), (2, 1)]]])))     # (2out)*3 = 5out + in
        self.assertFalse(self.proved(t(1, 1, [[[(1, 1)], [(1, 1)], [(2, 1)]],               # out*out = in
                                              [[(2, 1)], [(0, 1)], [(2, 1)]]])))            # in = in
        chain = [[[(3, 1)], [(2, 1)], [(1, 1)]], [[(2, 1)], [(2, 1)], [(3, 1)]]]            # t*in = out, in*in = t
        self.assertTrue(self.proved(t(1, 1, chain, n_internal=1)))
        self.assertFalse(self.proved(t(1, 1, chain[:1], n_internal=1)))                     # t is free

    def test_committed_output(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "analysis", "out", "propagation.csv")) as f:
            rows = f.read().split("\n")[1:-1]
        self.assertEqual(len(rows), 170)
        free = {q["query_id"] for q in queries.load_query_table() if q["free_output"]}
        self.assertFalse([r for r in rows if r.split(",")[0] in free and r.split(",")[3] == "1"])


if __name__ == "__main__":
    unittest.main()
