"""Expression compiler: typecheck + Verilog codegen in one recursive pass.

Every emet expression carries a *width* and a *maximum*, and spec/emet.md
computes the two independently. "Widths are structural" gives the width from
the shape alone -- `a + b` is max(wa,wb)+1, `a * b` is wa+wb, `a - b` is
max(wa,wb), `a / b` and `a % b` are wa -- and closes with "A width is a
property of an expression's shape and never of the values it can take".
"Maxima are computed the same way" gives the value range its own recursion
beside it.

The two meet in exactly one place: `Wn`, the firing counter's width, which
compile_unit sizes from a count's *maximum* and not from its width (emet.md:
`10 * T + 1` has maximum 655361, so `L_t`/`L_n` are 20 bits, narrower than
that expression's own 22-bit structural width -- "every maximum above fits the
width its expression's shape gives it").

**The emitted text is exactly `width` bits wide.** That invariant is what makes
"arithmetic does not wrap" true of the Verilog and not just of this compiler's
bookkeeping, and it is what makes a width observable: a concatenation or a
replication of a narrower expression puts its fields at different bit
positions. IEEE 1364-2005 Table 5-22 gives `+ - * / %` the self-determined
length max(L(lhs), L(rhs)) -- the wider *operand*, not the structural result --
and comparison operands form a self-determined context of their own, so
`a * b > 4'd10` with 4-bit `a`, `b` would multiply in 4 bits and report a
violation the language's own arithmetic does not have. `_sized` closes that by
zero-extending an operand up to the structural width; `~` is pinned the same
way, since it is context-determined and would otherwise invert bits the
expression does not have; and `_divide` closes the one case that runs the other
way, a divisor wider than its dividend.
"""

from dataclasses import dataclass, field

from . import ast
from .errors import EmetError


def bits_for(value: int) -> int:
    return max(1, value.bit_length())


def zero_extend(text: str, frm: int, to: int) -> str:
    """`text` (exactly `frm` bits) as an exactly-`to`-bits expression.

    A concatenation is self-determined (IEEE 1364-2005 Table 5-22), so the
    result keeps this width however wide the surrounding context is. Values are
    unsigned (spec/emet.md, "Values are unsigned integers"), so zero-extension
    preserves the value.
    """
    if to == frm:
        return text
    pad = "1'b0" if to - frm == 1 else f"{{{to - frm}{{1'b0}}}}"
    return "{" + f"{pad}, {text}" + "}"


@dataclass
class Obligation:
    """The `__range` check one partial operator (`-`, `/`, `%`) owes.

    Created where the operator is compiled and carried upwards by every
    expression that contains it -- including through a `let`, whose uses are
    its only windows -- so that one operator is one check however many
    positions it reaches. spec/emet.md, "Arithmetic does not wrap": "An
    operator belongs to exactly one block, so one operator is one check
    whatever its window: a subtraction inside a `let` used in two positions is
    one check, over the `||` of their windows".

    `windows` is filled in by compile_unit, one entry per position the
    expression is evaluated at (the table under that heading).
    """

    line: int
    cond: str
    hint: str
    windows: list = field(default_factory=list)

    def live_at(self, window: str) -> None:
        if window not in self.windows:
            self.windows.append(window)


@dataclass
class Sym:
    kind: str    # "port", "let", "sample", "dollar"
    width: int
    max_value: int
    vname: str    # the Verilog identifier this name compiles to
    subs: tuple = ()  # a `let`'s pending Obligations; see _c_EPort


@dataclass
class Result:
    text: str
    width: int
    max_value: int
    subs: list = field(default_factory=list)  # pending Obligations


class ExprCompiler:
    """Compiles one expression.

    `hint` names the position the expression sits in and ends up in the label
    of any `__range` check it owes; `sink` collects those Obligations in source
    order; `hoist` (width, text) -> name declares a named wire in the module
    being generated, which `_divide` needs and nothing else does.
    """

    def __init__(self, path, scope, hint="expr", sink=None, hoist=None, rewrite=None):
        self.path = path
        self.scope = scope
        self.hint = hint
        self.sink = sink if sink is not None else []
        self.hoist = hoist
        # Lets compile_unit intercept a node before its own dispatch compiles
        # it the ordinary way -- the pair encoding's `$t`/`$n` table
        # ("Counter encoding") is matched and rewritten here, on the node
        # itself, rather than by pre-walking a copy of the tree: a `rewrite`
        # that returns a `Result` wins outright, so `$t`/`$n` need never be
        # resolvable in `scope` at all for a pair-encoded property.
        self.rewrite = rewrite

    def error(self, line, msg):
        raise EmetError(self.path, line, msg)

    def _obligation(self, line, cond) -> Obligation:
        ob = Obligation(line, cond, self.hint)
        self.sink.append(ob)
        return ob

    def _sized(self, op, l: Result, r: Result, width: int, max_value: int, subs) -> Result:
        """An arithmetic `l op r` whose emitted text really is as wide as the
        structural width emet gives it.

        Verilog evaluates `+ - * / %` at max(L(lhs), L(rhs)) bits, so
        zero-extending the wider operand up to `width` raises the operation's
        self-determined length to it; the other operand is context-determined
        and the simulator extends it to match.
        """
        if width < max(l.width, r.width):
            self.error(0, f"internal: {op} narrower ({width}) than its operands")
        lt, rt = l.text, r.text
        if l.width >= r.width:
            lt = zero_extend(lt, l.width, width)
        else:
            rt = zero_extend(rt, r.width, width)
        return Result(f"(({lt}) {op} ({rt}))", width, max_value, subs)

    def _divide(self, op, l: Result, r: Result, line, subs) -> Result:
        """`a / b` and `a % b`, which are wa bits wide (emet.md, "Widths are
        structural") however wide the divisor is.

        This is the one operator whose Verilog self-determined length,
        max(L(a), L(b)), can *exceed* the width emet gives the expression. Both
        the quotient and the remainder are bounded by `a` wherever the `b >= 1`
        check holds ("Maxima are computed the same way": "`a - b`, `a / b` and
        `a % b` take max_a"), so the bits above wa are zero and narrowing to wa
        loses nothing -- but Verilog has no part-select on an expression, hence
        the named wire.
        """
        nat = max(l.width, r.width)
        text = f"(({zero_extend(l.text, l.width, nat)}) {op} ({r.text}))"
        if nat == l.width:
            return Result(text, l.width, l.max_value, subs)
        if self.hoist is None:
            self.error(line, f"internal: no wire sink for a narrowing '{op}'")
        name = self.hoist(nat, text)
        return Result(f"({name}[{l.width - 1}:0])", l.width, l.max_value, subs)

    def require_bit(self, r: Result, line, what):
        if r.width != 1:
            self.error(
                line,
                f"{what} must be 1 bit wide, got {r.width}; compare it "
                f"explicitly (x == N) or reduce it (|x, &x, ^x)",
            )

    def compile(self, node) -> Result:
        if self.rewrite is not None:
            r = self.rewrite(node)
            if r is not None:
                return r
        method = getattr(self, f"_c_{type(node).__name__}", None)
        if method is None:
            self.error(getattr(node, "line", 0), f"internal: no compiler for {type(node).__name__}")
        return method(node)

    def _c_EPort(self, node: ast.EPort) -> Result:
        sym = self.scope.get(node.name)
        if sym is None:
            self.error(node.line, f"undefined identifier '{node.name}'")
        # A `let` is combinational, so an expression that mentions one
        # evaluates its definition here too and carries its `__range`
        # obligations up to this use site (emet.md's per-position table: "a
        # `let` | every window above that its uses sit in"). A `sample` does
        # not: it is latched at the firing edge, and its obligation is pinned
        # there once, where compile_unit latches it.
        return Result(sym.vname, sym.width, sym.max_value, list(sym.subs))

    def _c_ENum(self, node: ast.ENum) -> Result:
        if node.width is not None:
            if node.value >= (1 << node.width):
                self.error(node.line, f"{node.value} does not fit in {node.width} bits")
            return Result(f"{node.width}'d{node.value}", node.width, node.value)
        # Always emit an explicit size: Verilog gives a bare unsized literal a
        # self-determined width (32 bits) inside a concatenation, which would
        # silently disagree with the width this compiler computed for it.
        w = bits_for(node.value)
        return Result(f"{w}'d{node.value}", w, node.value)

    def _c_EDollar(self, node: ast.EDollar) -> Result:
        sym = self.scope.get(node.name)
        if sym is None:
            self.error(node.line, f"{node.name} is not available in this pattern")
        return Result(sym.vname, sym.width, sym.max_value)

    def _c_EUnop(self, node: ast.EUnop) -> Result:
        r = self.compile(node.operand)
        if node.op == "!":
            self.require_bit(r, node.line, "operand of !")
            return Result(f"(!({r.text}))", 1, 1, r.subs)
        if node.op == "~":
            # `~i` is context-determined (IEEE 1364-2005 Table 5-22): in a wider
            # context Verilog extends `i` first and inverts the padding too, so
            # `(~a) == 8'd15` would compare 8'hff, not the 4-bit complement emet
            # means. The single-element concatenation pins it to its own width.
            return Result("{" + f"(~({r.text}))" + "}", r.width, (1 << r.width) - 1, r.subs)
        if node.op in ("&", "|", "^"):
            # The three reductions, told apart from the binary operators by
            # position (emet.md, "Expressions"). They are "the only way to
            # collapse a vector to one bit without comparing it, and are what
            # 'Conditions are one bit' below sends a wider expression to", and
            # have maximum 1 ("These one-bit forms have maximum 1").
            return Result(f"({node.op}({r.text}))", 1, 1, r.subs)
        self.error(node.line, f"internal: bad unop {node.op}")

    def _c_EBinop(self, node: ast.EBinop) -> Result:
        l = self.compile(node.left)
        r = self.compile(node.right)
        subs = l.subs + r.subs
        op = node.op
        if op in ("&&", "||"):
            self.require_bit(l, node.line, f"left operand of {op}")
            self.require_bit(r, node.line, f"right operand of {op}")
            return Result(f"(({l.text}) {op} ({r.text}))", 1, 1, subs)
        if op == "->":
            self.require_bit(l, node.line, "left operand of ->")
            self.require_bit(r, node.line, "right operand of ->")
            return Result(f"((!({l.text})) || ({r.text}))", 1, 1, subs)
        if op in ("==", "!=", "<", "<=", ">", ">="):
            return Result(f"(({l.text}) {op} ({r.text}))", 1, 1, subs)
        if op in ("&", "|", "^"):
            # Not monotone in its operands' maxima, so it takes the largest
            # value its own width admits ("Four forms are not monotone ...").
            w = max(l.width, r.width)
            return Result(f"(({l.text}) {op} ({r.text}))", w, (1 << w) - 1, subs)
        if op == "+":
            return self._sized("+", l, r, max(l.width, r.width) + 1,
                               l.max_value + r.max_value, subs)
        if op == "-":
            subs = subs + [self._obligation(node.line, f"(({l.text}) >= ({r.text}))")]
            return self._sized("-", l, r, max(l.width, r.width), l.max_value, subs)
        if op == "*":
            return self._sized("*", l, r, l.width + r.width,
                               l.max_value * r.max_value, subs)
        if op in ("/", "%"):
            # emet.md, "Arithmetic does not wrap": "`a / b` and `a % b` carry a
            # `__range` check that `b` is at least 1, the same shape a
            # subtraction's has". `a / 0` and `a % 0` have no value in emet --
            # in simulation the division is x and in formal it is some total
            # value, and this check is what keeps that disagreement
            # unobservable by failing, in both, at the edge it happens.
            subs = subs + [self._obligation(node.line, f"(({r.text}) >= 1)")]
            return self._divide(op, l, r, node.line, subs)
        self.error(node.line, f"internal: bad binop {op}")

    def _c_ETernary(self, node: ast.ETernary) -> Result:
        c = self.compile(node.cond)
        self.require_bit(c, node.line, "the '?' condition")
        a = self.compile(node.then)
        b = self.compile(node.els)
        # Both arms are context-determined, so Verilog sizes the conditional to
        # max(L(then), L(else)) -- which is the structural width emet gives it,
        # "with the narrower operand zero-extended".
        return Result(f"(({c.text}) ? ({a.text}) : ({b.text}))",
                      max(a.width, b.width), max(a.max_value, b.max_value),
                      c.subs + a.subs + b.subs)

    def _c_EConcat(self, node: ast.EConcat) -> Result:
        items = [self.compile(i) for i in node.items]
        subs = []
        for i in items:
            subs += i.subs
        return Result("{" + ", ".join(i.text for i in items) + "}",
                      sum(i.width for i in items), _concat_max(items), subs)

    def _c_ERepl(self, node: ast.ERepl) -> Result:
        if node.count < 1:
            self.error(node.line, "replication count must be at least 1")
        r = self.compile(node.expr)
        # "`{n{a}}` is that same rule over its n copies" -- so a two-fold
        # replication of a one-bit zero has maximum 0, not 3.
        return Result(f"{{{node.count}{{{r.text}}}}}", node.count * r.width,
                      _concat_max([r] * node.count), r.subs)

    def _selectable(self, node, what):
        """Verilog-2005 only allows a bit- or part-select on a name, so a
        select on anything else has to be a diagnostic here: emitting it would
        make iverilog, not the spec author, report the mistake."""
        if not isinstance(node.base, (ast.EPort, ast.EDollar)):
            self.error(node.line, f"{what} needs a port, let or sample name on its left")

    def _as_name(self, base: Result, line) -> str:
        """The name a select is taken from.

        `_selectable` has already checked the *source* is a name, and a name's
        compiled text is one too -- except for a `sample` inside a `<count>`,
        where compile_unit substitutes the sample's defining expression (the
        count is read at the firing edge, where the sample's own register still
        holds the previous firing's value). Verilog cannot select from that
        expression, so it gets a name here.
        """
        if base.text.isidentifier():
            return base.text
        if self.hoist is None:
            self.error(line, "internal: no wire sink for a select on a substituted sample")
        return self.hoist(base.width, base.text)

    def _c_EBitSel(self, node: ast.EBitSel) -> Result:
        self._selectable(node, "a bit-select")
        base = self.compile(node.base)
        if not (0 <= node.index < base.width):
            self.error(node.line, f"bit index {node.index} out of range for a {base.width}-bit value")
        return Result(f"({self._as_name(base, node.line)}[{node.index}])", 1, 1, base.subs)

    def _c_EPartSel(self, node: ast.EPartSel) -> Result:
        self._selectable(node, "a part-select")
        base = self.compile(node.base)
        if not (0 <= node.lo <= node.hi < base.width):
            self.error(node.line, f"part-select [{node.hi}:{node.lo}] out of range for a {base.width}-bit value")
        w = node.hi - node.lo + 1
        name = self._as_name(base, node.line)
        return Result(f"({name}[{node.hi}:{node.lo}])", w, (1 << w) - 1, base.subs)


def _concat_max(items) -> int:
    """emet.md, "Maxima are computed the same way": `{a, b}` is
    max_a * 2^wb + max_b, left to right over every field."""
    mv = 0
    for i in items:
        mv = mv * (1 << i.width) + i.max_value
    return mv
