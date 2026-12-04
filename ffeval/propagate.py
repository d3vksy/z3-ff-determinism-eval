"""A determinism check on R1CS by propagation: no solver, sound but incomplete.

A wire is *determined* when any two satisfying assignments that agree on the inputs give it the same value.
The constant wire and the inputs are determined. Two rules add wires.

linear  A constraint A*B = C in which exactly one wire s is not determined, and s occurs neither in A nor
        in B, or occurs in one factor while the other factor is a nonzero constant. The constraint then
        reads k*s = v, where v depends on determined wires only and k is a constant; s is determined when
        k != 0.
bits    A constraint that is linear (one factor is a constant, or the product is zero) in which every wire
        that is not determined is Boolean (the system contains b*(b - 1) = 0 for it) and the coefficients
        of these wires are +-m*2^e with distinct exponents e and m*sum(2^e) < p. For two solutions the
        differences d in {-1, 0, 1} satisfy m*sum(2^e*d) = 0 (mod p). The bound turns this into an equation
        over the integers, and a signed sum of distinct powers of two is zero only when every d is zero.

If every output is determined, the determinism query of the circuit is unsat. A failure proves nothing.
"""
from collections import deque


def _lc(terms, p):
    out = {}
    for w, c in terms:
        out[w] = (out.get(w, 0) + c) % p
    return {w: c for w, c in out.items() if c}


def _boolean_wires(cons, p):
    """Wires b with a constraint equivalent to b*(b - 1) = 0."""
    found = set()
    for a, b, c in cons:
        if not c:  # (k*b) * (m*b - m) = 0
            for x, y in ((a, b), (b, a)):
                if len(x) == 1 and 0 not in x:
                    w = next(iter(x))
                    if set(y) == {w, 0} and (y[w] + y[0]) % p == 0:
                        found.add(w)
        elif len(a) == 1 and a.keys() == b.keys() == c.keys() and 0 not in a:  # (k*b) * (m*b) = (k*m)*b
            w = next(iter(a))
            if (a[w] * b[w] - c[w]) % p == 0:
                found.add(w)
    return found


def _linear_form(a, b, c, p):
    """The constraint as sum(coef*wire) = 0 when it is linear, else None."""
    if not a or not b:
        return dict(c)
    for k, x in ((a, b), (b, a)):
        if set(k) == {0}:
            lin = {w: (k[0] * v) % p for w, v in x.items()}
            for w, v in c.items():
                lin[w] = (lin.get(w, 0) - v) % p
            return {w: v for w, v in lin.items() if v}
    return None


def _bit_rule(lin, known, boolean, p):
    """The wires fixed by the bits rule, or an empty list."""
    free = [w for w in lin if w not in known]
    if not free or any(w not in boolean for w in free):
        return []
    for sign in (1, -1):
        coefs = [lin[w] if sign == 1 else p - lin[w] for w in free]
        m = min(coefs)
        if any(k % m for k in coefs):
            continue
        powers = [k // m for k in coefs]
        if all(q & (q - 1) == 0 for q in powers) and len(set(powers)) == len(powers) and m * sum(powers) < p:
            return free
    return []


def prove(system):
    """-> dict(proved, n_outputs, determined_outputs, linear, bits) for a system from r1cs.read_r1cs."""
    p = system["prime"]
    n_out = system["n_pub_out"]
    n_in = system["n_pub_in"] + system["n_prv_in"]
    cons = [tuple(_lc(t, p) for t in k) for k in system["constraints"]]
    boolean = _boolean_wires(cons, p)
    known = set(range(1 + n_out, 1 + n_out + n_in))
    known.add(0)
    uses = {}
    for i, k in enumerate(cons):
        for lc in k:
            for w in lc:
                uses.setdefault(w, []).append(i)
    todo = deque(range(len(cons)))
    queued = set(todo)
    count = {"linear": 0, "bits": 0}

    def learn(wires, rule):
        count[rule] += 1
        for w in wires:
            known.add(w)
            for i in uses.get(w, ()):
                if i not in queued:
                    queued.add(i)
                    todo.append(i)

    while todo:
        i = todo.popleft()
        queued.discard(i)
        a, b, c = cons[i]
        free = {w for lc in (a, b, c) for w in lc if w not in known}
        if not free:
            continue
        if len(free) == 1:
            s = next(iter(free))
            if s not in a and s not in b:
                learn([s], "linear")
                continue
            hit = False
            for x, y in ((a, b), (b, a)):
                if s in x and set(y) == {0} and (x[s] * y[0] - c.get(s, 0)) % p:
                    hit = True
            if hit:
                learn([s], "linear")
                continue
        lin = _linear_form(a, b, c, p)
        if lin is not None:
            fixed = _bit_rule(lin, known, boolean, p)
            if fixed:
                learn(fixed, "bits")
    outs = range(1, 1 + n_out)
    done = sum(1 for w in outs if w in known)
    return dict(proved=done == n_out, n_outputs=n_out, determined_outputs=done,
                linear=count["linear"], bits=count["bits"])
