"""Independent model checks: evaluate every assert of a query under the model a solver printed,
with Python integers mod p. No solver code is involved.

check_model          the experiment's own queries (one command per line, see r1cs.query_lines)
generic_check_model  external .smt2 files (let, Boolean structure, one prime field)
"""
import re

_TOK = re.compile(r"\(|\)|[^\s()]+")


_FFHASH = re.compile(r"#f(-?\d+)m(\d+)$")


_FFAS = re.compile(r"ff(-?\d+)$")


class ModelError(Exception):
    pass


class MissingValue(Exception):
    pass


def parse_sexprs(text):
    stack = [[]]
    for tok in _TOK.findall(text):
        if tok == "(":
            stack.append([])
        elif tok == ")":
            if len(stack) == 1:
                raise ModelError("unbalanced ')'")
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(tok)
    if len(stack) != 1:
        raise ModelError("unbalanced '('")
    return stack[0]


def _ff_value(t, p):
    """Field literal: '#f<v>m<p>' or (as ff<v> <sort>). -> int or None"""
    if isinstance(t, str):
        m = _FFHASH.match(t)
        if m:
            if int(m.group(2)) != p:
                raise ModelError("literal with another modulus")
            return int(m.group(1)) % p
        return None
    if len(t) == 3 and t[0] == "as" and isinstance(t[1], str):
        m = _FFAS.match(t[1])
        if m:
            s = t[2]
            if isinstance(s, list) and not (len(s) == 3 and s[0] == "_" and s[1] == "FiniteField" and int(s[2]) == p):
                raise ModelError("literal with another sort")
            return int(m.group(1)) % p
    return None


def _term(t, env, p):
    v = _ff_value(t, p)
    if v is not None:
        return v
    if isinstance(t, str):
        if t not in env:
            raise MissingValue(t)
        return env[t]
    head = t[0]
    if head == "ff.add":
        s = 0
        for a in t[1:]:
            s += _term(a, env, p)
        return s % p
    if head == "ff.mul":
        s = 1
        for a in t[1:]:
            s = (s * _term(a, env, p)) % p
        return s
    if head == "ff.neg" and len(t) == 2:
        return (-_term(t[1], env, p)) % p
    raise ModelError("unsupported term %r" % (head,))


def _formula(t, env, p):
    if t == "false":
        return False
    if t == "true":
        return True
    if isinstance(t, list) and t:
        head = t[0]
        if head == "=" and len(t) >= 3:
            vals = [_term(a, env, p) for a in t[1:]]
            return all(v == vals[0] for v in vals)
        if head == "not" and len(t) == 2:
            return not _formula(t[1], env, p)
        if head == "or":
            return any(_formula(a, env, p) for a in t[1:])
        if head == "and":
            return all(_formula(a, env, p) for a in t[1:])
    raise ModelError("unsupported formula")


def parse_model(stdout_text, p):
    """Solver stdout after 'sat' -> {name: value}. Accepts the Z3 form
    (define-fun x () F (as ff5 (_ FiniteField p))) and the cvc5 form
    (define-fun x () (_ FiniteField p) #f5m<p>)."""
    lines = stdout_text.split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or lines[i].strip() != "sat":
        raise ModelError("first line is not sat")
    rest = "\n".join(lines[i + 1:])
    if "(error" in rest:
        raise ModelError("solver printed an error after sat")
    forms = parse_sexprs(rest)
    if not forms:
        return None
    if len(forms) != 1 or not isinstance(forms[0], list):
        raise ModelError("unexpected model layout")
    env = {}
    for d in forms[0]:
        if not (isinstance(d, list) and len(d) == 5 and d[0] == "define-fun" and d[2] == []):
            raise ModelError("unexpected model entry")
        name = d[1]
        v = _ff_value(d[4], p)
        if v is None:
            raise ModelError("unexpected model value for %s" % name)
        if name in env:
            raise ModelError("duplicate model entry %s" % name)
        env[name] = v
    return env


def check_model(query_path, stdout_text):
    """-> 'ok' | 'invalid:<line>' | 'incomplete:<symbol>' | 'no_model' | 'error:<why>'"""
    try:
        p = None
        env = None
        n_assert = 0
        with open(query_path, "r") as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                forms = parse_sexprs(line)
                if len(forms) != 1 or not isinstance(forms[0], list) or not forms[0]:
                    return "error:line %d is not one command" % lineno
                c = forms[0]
                head = c[0]
                if head == "define-sort":
                    if not (len(c) == 4 and c[1] == "F" and c[2] == [] and isinstance(c[3], list)
                            and c[3][:2] == ["_", "FiniteField"]):
                        return "error:unexpected define-sort"
                    p = int(c[3][2])
                    env = parse_model(stdout_text, p)
                    if env is None:
                        return "no_model"
                elif head == "assert":
                    if env is None or len(c) != 2:
                        return "error:assert before sort"
                    n_assert += 1
                    if not _formula(c[1], env, p):
                        return "invalid:line %d" % lineno
                elif head in ("set-logic", "declare-const", "check-sat", "get-model", "set-info", "set-option", "exit"):
                    continue
                else:
                    return "error:unsupported command %s" % head
        if n_assert == 0:
            return "error:no assert"
        return "ok"
    except MissingValue as e:
        return "incomplete:%s" % e
    except (ModelError, ValueError, IndexError) as e:
        return "error:%s" % (str(e)[:80],)


# ---- external suites
_HASHLIT = re.compile(r"#f(-?\d+)m(\d+)$")
_ASLIT = re.compile(r"ff(-?\d+)$")


def _sort_prime(s, sorts):
    """sort expression -> prime (int), 'Bool', or None"""
    if s == "Bool":
        return "Bool"
    if isinstance(s, str):
        return sorts.get(s)
    if len(s) == 3 and s[0] == "_" and s[1] == "FiniteField":
        return int(s[2])
    return None


def _literal(t, p):
    if isinstance(t, str):
        m = _HASHLIT.match(t)
        if m:
            if int(m.group(2)) != p:
                raise ModelError("literal with another modulus")
            return int(m.group(1)) % p
        return None
    if len(t) == 3 and t[0] == "as" and isinstance(t[1], str):
        m = _ASLIT.match(t[1])
        if m:
            return int(m.group(1)) % p
    return None


class _Scope(object):
    """let bindings of one _ev call; names not found here are looked up in the enclosing scope"""
    __slots__ = ("d", "parent")

    def __init__(self, parent):
        self.d = {}
        self.parent = parent


def _lookup(env, name):
    while isinstance(env, _Scope):
        if name in env.d:
            return env.d[name]
        env = env.parent
    if name not in env:
        raise MissingValue(name)
    return env[name]


def _ev(t, env, p):
    """Evaluate a term or formula. A chain of nested lets is followed in a loop (its depth is unbounded)."""
    own = None
    while True:
        if isinstance(t, str):
            if t == "true":
                return True
            if t == "false":
                return False
            v = _literal(t, p)
            if v is not None:
                return v
            return _lookup(env, t)
        if not t:
            raise ModelError("empty term")
        head = t[0]
        if head == "let":
            vals = [(b[0], _ev(b[1], env, p)) for b in t[1]]
            if own is None:
                own = _Scope(env)
                env = own
            for k, v in vals:
                own.d[k] = v
            t = t[2]
            continue
        break
    v = _literal(t, p)
    if v is not None:
        return v
    if head == "!":                                       # annotated term
        return _ev(t[1], env, p)
    a = [_ev(x, env, p) for x in t[1:]]
    if head == "ff.add":
        return sum(a) % p
    if head == "ff.mul":
        r = 1
        for x in a:
            r = (r * x) % p
        return r
    if head == "ff.neg" and len(a) == 1:
        return (-a[0]) % p
    if head == "ff.bitsum":
        return sum(x << i for i, x in enumerate(a)) % p
    if head == "=":
        return all(x == a[0] for x in a)
    if head == "distinct":
        return len(set(a)) == len(a)
    if head == "not" and len(a) == 1:
        return not a[0]
    if head == "and":
        return all(a)
    if head == "or":
        return any(a)
    if head == "=>":
        r = a[-1]
        for x in reversed(a[:-1]):
            r = (not x) or r
        return r
    if head == "xor":
        r = False
        for x in a:
            r = r != bool(x)
        return r
    if head == "ite" and len(a) == 3:
        return a[1] if a[0] else a[2]
    raise ModelError("unsupported operator %r" % (head,))


def generic_check_model(query_path, stdout_text):
    """-> 'ok' | 'invalid:assert <n>' | 'incomplete:<symbol>' | 'no_model' | 'error:<why>'"""
    try:
        lines = stdout_text.split("\n")
        i = 0
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i >= len(lines) or lines[i].strip() != "sat":
            return "error:first line is not sat"
        rest = "\n".join(lines[i + 1:])
        if "(error" in rest:
            return "error:solver printed an error after sat"
        mforms = parse_sexprs(rest)
        if not mforms:
            return "no_model"
        if len(mforms) != 1 or not isinstance(mforms[0], list):
            return "error:unexpected model layout"
        with open(query_path, "r", errors="replace") as f:
            qforms = parse_sexprs(re.sub(r"(?m);.*$", "", f.read()))
        sorts, primes, asserts = {}, set(), []
        for c in qforms:
            if not isinstance(c, list) or not c:
                return "error:unexpected top-level token"
            head = c[0]
            if head == "define-sort":
                pr = _sort_prime(c[3], sorts)
                if pr is None:
                    return "error:unsupported sort definition"
                sorts[c[1]] = pr
                if pr != "Bool":
                    primes.add(pr)
            elif head in ("declare-fun", "declare-const"):
                s = c[3] if head == "declare-fun" else c[2]
                if head == "declare-fun" and c[2] != []:
                    return "error:function symbols are not supported"
                pr = _sort_prime(s, sorts)
                if pr is None:
                    return "error:unsupported sort in declaration"
                if pr != "Bool":
                    primes.add(pr)
            elif head == "assert":
                asserts.append(c[1])
            elif head in ("set-logic", "set-info", "set-option", "check-sat", "get-model", "exit"):
                continue
            else:
                return "error:unsupported command %s" % head
        if len(primes) != 1:
            return "error:%d prime fields in one query" % len(primes)
        p = primes.pop()
        env = {}
        for d in mforms[0]:
            if not (isinstance(d, list) and len(d) == 5 and d[0] == "define-fun" and d[2] == []):
                return "error:unexpected model entry"
            val = d[4]
            if val in ("true", "false"):
                v = (val == "true")
            else:
                v = _literal(val, p)
                if v is None:
                    return "error:unexpected model value for %s" % d[1]
            env[d[1]] = v
        if not asserts:
            return "error:no assert"
        for n, a in enumerate(asserts, 1):
            if _ev(a, env, p) is not True:
                return "invalid:assert %d" % n
        return "ok"
    except MissingValue as e:
        return "incomplete:%s" % e
    except (ModelError, ValueError, IndexError, TypeError, RecursionError) as e:
        return "error:%s" % (str(e)[:80],)
