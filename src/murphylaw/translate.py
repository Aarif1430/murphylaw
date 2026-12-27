"""Writes the decisions of a Python file in Dafny, so that they can be proved equal to the proved ones.

It knows a small part of Python and refuses the rest. It must never guess: a wrong translation could prove something
false. It relies on every value having its annotated type, which a type checker has to ensure.
"""

import ast
import builtins
from dataclasses import dataclass, field, replace

BUILTINS = {"all", "any", "len", "sum"}
# Used by the translation itself, or with a meaning of their own in Dafny.
DAFNY = (
    "Option Some Sum abstract allocated array as assert assume bool break by calc case char class codatatype const "
    "constructor continue copredicate datatype decreases else ensures exists expect export extends extern false for "
    "forall fresh function ghost if imap import in include inductive int invariant is iset iterator label least lemma "
    "locals map match method modifies modify module multiset nat new newtype null object old opaque opened print "
    "predicate provides reads real refines requires return returns reveal reveals seq set static string then this "
    "trait true twostate type unchanged var where while witness yield yields ORDINAL"
)
TAKEN = set(DAFNY.split())
SIGNS: dict[type[ast.AST], str] = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}
PRELUDE = """\
  datatype Option<T> = None | Some(value: T)

  function Sum(numbers: seq<int>): int { if |numbers| == 0 then 0 else numbers[0] + Sum(numbers[1..]) }
"""


class Unsupported(Exception):
    """Python that has no translation here."""

    def __init__(self, node: ast.AST, problem: str) -> None:
        super().__init__(f"line {getattr(node, 'lineno', '?')}: {problem}")


@dataclass(frozen=True)
class Type:
    name: str  # int, bool, str, None, optional, list, tuple, or a dataclass
    of: "Type | None" = None  # what an optional, list or tuple holds; None: an empty one

    def dafny(self, module: str = "") -> str:
        if self.name == "str":
            return "string"
        if self.of is None:
            return self.name if self.name in ("int", "bool") else module + self.name
        inner = self.of.dafny(module)
        return f"{module}Option<{inner}>" if self.name == "optional" else f"seq<{inner}>"


INT, BOOL, STR, NONE = Type("int"), Type("bool"), Type("str"), Type("None")


@dataclass(frozen=True)
class Function:
    name: str  # in Dafny
    parameters: dict[str, Type]
    defaults: dict[str, str]  # already in Dafny
    returns: Type
    is_property: bool = False


@dataclass
class Class:
    fields: dict[str, Type] = field(default_factory=dict)
    defaults: dict[str, str] = field(default_factory=dict)
    methods: dict[str, Function] = field(default_factory=dict)


@dataclass(frozen=True)
class Scope:
    names: dict[str, Type] = field(default_factory=dict)
    known: frozenset[str] = frozenset()  # what was already checked not to be None, such as "look.price"

    def bind(self, name: str, type: Type) -> "Scope":
        known = frozenset(key for key in self.known if key.partition(".")[0] != name)
        return Scope({**self.names, name: type}, known)

    def knowing(self, facts: set[str]) -> "Scope":
        return replace(self, known=self.known | facts)


class Translation:
    def __init__(self, source: str, module: str) -> None:
        self.module = module
        self.constants: dict[str, Type] = {}
        self.classes: dict[str, Class] = {}
        self.functions: dict[str, Function] = {}  # only the ones above the current line, so no recursion
        self.all: dict[str, Function] = {}  # with the methods, by their name in Dafny
        self.names: set[str] = set()
        self.lines: list[str] = []
        self.inside = ""  # the function being translated
        self.lists = 0
        tree = ast.parse(source)
        self._name(tree, module)
        self.top_level = {name for node in tree.body if (name := _defined(node))}
        for position, node in enumerate(tree.body):
            if not (position == 0 and _is_docstring(node)):
                self._statement(node)

    def signature(self, function: str) -> tuple[str, str]:
        """The parameters of a function and a call with them, as a proof outside this module writes them."""
        parameters = self.all[function].parameters
        listed = ", ".join(f"{name}: {type.dafny(f'{self.module}.')}" for name, type in parameters.items())
        return f"({listed})", f"{self.module}.{function}({', '.join(parameters)})"

    def without_body(self, function: str) -> str:
        """The same as `dafny`, but nothing says what this function answers."""
        start = f"  function {function}("
        lines = [line.partition("\n")[0] if line.startswith(start) else line for line in self.lines]
        return f"module {self.module} {{\n{PRELUDE}\n" + "\n".join(lines) + "\n}\n"

    def dafny(self) -> str:
        return f"module {self.module} {{\n{PRELUDE}\n" + "\n".join(self.lines) + "\n}\n"

    # ---------- The file ----------

    def _statement(self, node: ast.stmt) -> None:
        match node:
            case ast.ImportFrom(
                module="dataclasses", names=[ast.alias(name="dataclass", asname=None)], level=0
            ):
                return
            case ast.Assign(targets=[ast.Name(id=name)], value=value):
                text, type = self.expression(value, Scope())
            case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation, value=ast.expr() as value):
                type = self.type(annotation)
                text = self.fit(value, Scope(), type)
            case ast.ClassDef():
                self._class(node)
                return
            case ast.FunctionDef():
                if node.decorator_list:
                    raise Unsupported(node, "a decorated function")
                self._new_name(node, node.name)
                self.functions[node.name] = self._function(node, node.name, {})
                return
            case _:
                raise Unsupported(node, f"{_what(node)} outside a function")
        self._new_name(node, name)
        self.constants[name] = type
        self.lines.append(f"  const {name}: {type.dafny()} := {text}")

    def _class(self, node: ast.ClassDef) -> None:
        if [ast.unparse(each) for each in node.decorator_list] != ["dataclass(frozen=True)"]:
            raise Unsupported(node, "a class that is not exactly @dataclass(frozen=True)")
        if node.bases or node.keywords or node.type_params:
            raise Unsupported(node, "a class with a base class or type parameters")
        self._new_name(node, node.name)
        made = Class()
        body = node.body[1:] if _is_docstring(node.body[0]) else node.body
        for each in body:
            match each:
                case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation, value=value, simple=1):
                    self._own_name(each, name)
                    if name in made.fields:
                        raise Unsupported(each, f"a second {name}")
                    made.fields[name] = self.type(annotation)
                    if value is not None:
                        made.defaults[name] = self.fit(value, Scope(), made.fields[name])
                case ast.FunctionDef():
                    pass
                case _:
                    raise Unsupported(each, f"{_what(each)} in a class")
        fields = ", ".join(f"{name}: {type.dafny()}" for name, type in made.fields.items())
        self.lines.append(f"  datatype {node.name} = {node.name}({fields})")
        self.classes[node.name] = made
        for each in body:
            if isinstance(each, ast.FunctionDef):
                self._own_name(each, each.name)
                if each.name in made.fields or each.name in made.methods:
                    raise Unsupported(each, f"a second {each.name}")
                decorators = [ast.unparse(decorator) for decorator in each.decorator_list]
                if decorators not in ([], ["property"]):
                    raise Unsupported(each, "a decorated method")
                if (
                    not each.args.args
                    or each.args.args[0].annotation
                    or each.args.defaults[len(each.args.args) - 1 :]
                ):
                    raise Unsupported(each, "a method without a plain self")
                own = {each.args.args[0].arg: Type(node.name)}
                function = self._function(each, f"{node.name}_{each.name}", own)
                if decorators and len(function.parameters) != 1:
                    raise Unsupported(each, "a property with parameters")
                made.methods[each.name] = replace(function, is_property=bool(decorators))

    def _function(self, node: ast.FunctionDef, name: str, own: dict[str, Type]) -> Function:
        given = node.args
        if given.posonlyargs or given.kwonlyargs or given.vararg or given.kwarg or node.type_params:
            raise Unsupported(node, "special parameters")
        if node.returns is None:
            raise Unsupported(node, f"{node.name} without a return type")
        parameters = dict(own)
        for each in given.args[len(own) :]:
            if each.annotation is None:
                raise Unsupported(each, f"{each.arg} without a type")
            parameters[each.arg] = self.type(each.annotation)
        for each in parameters:
            self._own_name(node, each)
        with_default = list(parameters)[len(parameters) - len(given.defaults) :]
        defaults = {
            each: self.fit(value, Scope(), parameters[each])
            for each, value in zip(with_default, given.defaults, strict=True)
        }
        # Assigned anywhere in a function, a name is never the global one, not even above that line.
        for each in ast.walk(node):
            if isinstance(each, ast.Name) and isinstance(each.ctx, ast.Store):
                self._own_name(each, each.id)
        if name in self.all:
            raise Unsupported(node, f"a second {name}")
        function = Function(name, parameters, defaults, self.type(node.returns))
        self.all[name] = function
        self.inside, self.lists = name, 0
        body = node.body[1:] if _is_docstring(node.body[0]) else node.body
        text = self._block(node, body, Scope(parameters), function.returns)
        listed = ", ".join(f"{each}: {type.dafny()}" for each, type in parameters.items())
        self.lines.append(f"  function {name}({listed}): {function.returns.dafny()}\n  {{\n    {text}\n  }}")
        return function

    def _block(self, parent: ast.AST, body: list[ast.stmt], scope: Scope, returns: Type) -> str:
        """The value that the function returns when it runs these statements."""
        if not body:
            raise Unsupported(parent, "a path that ends without a return")
        first, rest = body[0], body[1:]
        match first:
            case ast.Return(value=value):
                if rest:
                    raise Unsupported(rest[0], "code after a return")
                return self.fit(value or ast.Constant(None), scope, returns)
            case ast.If(test=test, body=yes, orelse=no):
                condition = self.fit(test, scope, BOOL)
                # What follows the `if` runs after either branch, unless that branch has returned.
                then = self._block(first, _followed(yes, rest), scope.knowing(facts(test, True)), returns)
                other = self._block(first, _followed(no, rest), scope.knowing(facts(test, False)), returns)
                return f"if {condition} then\n    ({then})\n    else ({other})"
            case ast.Assign(targets=[ast.Name(id=name)], value=value):
                text, type = self.expression(value, scope)
                if type == NONE or (type.name in ("list", "tuple") and type.of is None):
                    raise Unsupported(first, f"{name} needs a type, as in `{name}: int | None = None`")
            case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation, value=ast.expr() as value):
                type = self.type(annotation)
                text = self.fit(value, scope, type)
            case _:
                raise Unsupported(first, _what(first))
        return f"var {name}: {type.dafny()} := {text};\n    {self._block(first, rest, scope.bind(name, type), returns)}"

    # ---------- Types ----------

    def type(self, node: ast.expr) -> Type:
        match node:
            case ast.Name(id="int" | "bool" | "str" as name):
                return Type(name)
            case ast.Name(id=name) if name in self.classes:
                return Type(name)
            case ast.BinOp(op=ast.BitOr(), left=left, right=ast.Constant(value=None)):
                inner = self.type(left)
                if inner.name != "optional":
                    return Type("optional", inner)
            case ast.Subscript(value=ast.Name(id="list"), slice=item):
                return Type("list", self.type(item))
            case ast.Subscript(
                value=ast.Name(id="tuple"), slice=ast.Tuple(elts=[item, ast.Constant(value=dots)])
            ):
                if dots is ...:
                    return Type("tuple", self.type(item))
        raise Unsupported(node, f"the type {ast.unparse(node)}")

    def fit(self, node: ast.expr, scope: Scope, wanted: Type) -> str:
        """The expression as a value of the wanted type."""
        return self._fit(node, *self.expression(node, scope), wanted)

    def _fit(self, node: ast.expr, text: str, type: Type, wanted: Type) -> str:
        if type == wanted or (
            type.of is None and type.name in ("list", "tuple") and type.name == wanted.name
        ):
            return text
        if wanted.name == "optional" and wanted.of is not None:
            return "None" if type == NONE else f"Some({self._fit(node, text, type, wanted.of)})"
        if type == Type("optional", wanted):
            raise Unsupported(node, f"{ast.unparse(node)} may be None here")
        raise Unsupported(node, f"{ast.unparse(node)} is {type.dafny()}, not {wanted.dafny()}")

    def _common(self, node: ast.expr, one: Type, other: Type) -> Type:
        """The type that holds both."""
        for wanted in (one, other, Type("optional", one), Type("optional", other)):
            try:
                self._fit(node, "", one, wanted)
                self._fit(node, "", other, wanted)
            except Unsupported:
                continue
            if wanted.of != NONE:
                return wanted
        raise Unsupported(node, f"{one.dafny()} beside {other.dafny()}")

    # ---------- Expressions: their text in Dafny, and their type ----------

    def expression(self, node: ast.expr, scope: Scope) -> tuple[str, Type]:
        text, type = self._raw(node, scope)
        if type.name == "optional" and type.of is not None and _path(node) in scope.known:
            return f"{text}.value", type.of  # Dafny proves that it is not None
        return text, type

    def _raw(self, node: ast.expr, scope: Scope) -> tuple[str, Type]:
        match node:
            case ast.Constant(value=value):
                return self._constant(node, value)
            case ast.Name(id=name):
                type = scope.names.get(name) or self.constants.get(name)
                if type is None:
                    raise Unsupported(node, f"{name} is not known here")
                return name, type
            case ast.Attribute(value=value, attr=name):
                text, type = self.expression(value, scope)
                owner = self.classes.get(type.name)
                if owner and name in owner.fields:
                    return f"{text}.{name}", owner.fields[name]
                if owner and name in owner.methods and owner.methods[name].is_property:
                    return f"{owner.methods[name].name}({text})", owner.methods[name].returns
                raise Unsupported(node, f"{ast.unparse(node)}, of a value that is {type.dafny()}")
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                return f"(!{self.fit(operand, scope, BOOL)})", BOOL
            case ast.UnaryOp(op=ast.USub(), operand=operand):
                return f"(-{self.fit(operand, scope, INT)})", INT
            case ast.BinOp(left=left, op=ast.Add() | ast.Sub() | ast.Mult() as operator, right=right):
                sign = SIGNS[operator.__class__]
                one, type = self.expression(left, scope)
                joined = sign == "+" and type.name in ("str", "list", "tuple") and (type.of or type == STR)
                if type != INT and not joined:
                    raise Unsupported(node, f"{sign} on {type.dafny()}")
                return f"({one} {sign} {self.fit(right, scope, type)})", type
            case ast.BoolOp(op=operator, values=values):
                so_far, texts = scope, []
                for value in values:
                    texts.append(self.fit(value, so_far, BOOL))
                    so_far = so_far.knowing(facts(value, isinstance(operator, ast.And)))
                return "(" + (" && " if isinstance(operator, ast.And) else " || ").join(texts) + ")", BOOL
            case ast.Compare(left=left, ops=operators, comparators=others):
                pairs = zip([left, *others], operators, others, strict=False)
                return "(" + " && ".join(self._compare(node, *pair, scope) for pair in pairs) + ")", BOOL
            case ast.IfExp(test=test, body=yes, orelse=no):
                condition = self.fit(test, scope, BOOL)
                one, one_type = self.expression(yes, scope.knowing(facts(test, True)))
                other, other_type = self.expression(no, scope.knowing(facts(test, False)))
                type = self._common(node, one_type, other_type)
                one, other = self._fit(yes, one, one_type, type), self._fit(no, other, other_type, type)
                return f"(if {condition} then {one} else {other})", type
            case ast.List(elts=items) | ast.Tuple(elts=items):
                name = "list" if isinstance(node, ast.List) else "tuple"
                if not items:
                    return "[]", Type(name)
                type = self.expression(items[0], scope)[1]
                return "[" + ", ".join(self.fit(item, scope, type) for item in items) + "]", Type(name, type)
            case ast.ListComp():
                return self._list(node, scope)
            case ast.Call():
                return self._call(node, scope)
        raise Unsupported(node, f"{_what(node)}: {ast.unparse(node)}")

    def _constant(self, node: ast.expr, value: object) -> tuple[str, Type]:
        if value is None:
            return "None", NONE
        if isinstance(value, bool):
            return str(value).lower(), BOOL
        if isinstance(value, int):
            return str(value), INT
        if (
            isinstance(value, str)
            and value.isascii()
            and value.isprintable()
            and not set(value) & {'"', "\\"}
        ):
            return f'"{value}"', STR
        raise Unsupported(node, f"the value {value!r}")

    def _compare(
        self, node: ast.expr, left: ast.expr, operator: ast.cmpop, right: ast.expr, scope: Scope
    ) -> str:
        match operator:
            case ast.Lt() | ast.LtE() | ast.Gt() | ast.GtE():
                sign = SIGNS[operator.__class__]
                return f"{self.fit(left, scope, INT)} {sign} {self.fit(right, scope, INT)}"
            case ast.Is() | ast.IsNot() if _is_none(right):
                text, type = self._raw(left, scope)
                if type.name != "optional":
                    raise Unsupported(node, f"{ast.unparse(left)} is never None")
                return f"{text}.{'None' if isinstance(operator, ast.Is) else 'Some'}?"
            case ast.Eq() | ast.NotEq():
                (one, one_type), (other, other_type) = (
                    self.expression(left, scope),
                    self.expression(right, scope),
                )
                type = self._common(node, one_type, other_type)
                sign = "==" if isinstance(operator, ast.Eq) else "!="
                return f"{self._fit(left, one, one_type, type)} {sign} {self._fit(right, other, other_type, type)}"
        raise Unsupported(node, ast.unparse(node))

    def _loop(self, node: ast.ListComp | ast.GeneratorExp, scope: Scope) -> tuple[str, Type, str, Scope, str]:
        """What it goes over, the type and name of one item, the scope for that item, and the condition on it."""
        match node.generators:
            case [ast.comprehension(target=ast.Name(id=name), iter=over, ifs=conditions, is_async=0)]:
                items, type = self.expression(over, scope)
                if type.name not in ("list", "tuple") or type.of is None:
                    raise Unsupported(over, f"a loop over {type.dafny()}")
                inner, texts = scope.bind(name, type.of), []
                for condition in conditions:
                    texts.append(self.fit(condition, inner, BOOL))
                    inner = inner.knowing(facts(condition, True))
                return items, type.of, name, inner, " && ".join(texts) or "true"
        raise Unsupported(node, "a loop inside a loop")

    def _list(self, node: ast.ListComp | ast.GeneratorExp, scope: Scope) -> tuple[str, Type]:
        """Dafny needs a function of its own for this, which gets the names that it uses."""
        items, item, name, _, _ = self._loop(node, scope)
        parts = [part for each in (node.elt, *node.generators[0].ifs) for part in ast.walk(each)]
        used = {part.id for part in parts if isinstance(part, ast.Name)} - {name}
        outside = {each: self.expression(ast.Name(each), scope) for each in scope.names if each in used}
        self.lists += 1
        helper = f"{self.inside}_list{self.lists}"
        # Inside the helper, only the names that it was given hold.
        inside = Scope({each: type for each, (_, type) in outside.items()}).bind("items'", Type("list", item))
        over = ast.comprehension(node.generators[0].target, ast.Name("items'"), node.generators[0].ifs, 0)
        _, _, _, scope, condition = self._loop(ast.ListComp(node.elt, [over]), inside)
        text, type = self.expression(node.elt, scope)
        if type == NONE or (type.name in ("list", "tuple") and type.of is None):
            raise Unsupported(node, "a list whose items have no clear type")
        extra = "".join(f", {each}: {type.dafny()}" for each, (_, type) in outside.items())
        more = "".join(f", {each}" for each in outside)
        self.lines.append(
            f"  function {helper}(items': seq<{item.dafny()}>{extra}): seq<{type.dafny()}>\n  {{\n"
            f"    if |items'| == 0 then [] else\n"
            f"    (var {name} := items'[0]; if {condition} then [{text}] else [])"
            f" + {helper}(items'[1..]{more})\n  }}"
        )
        return f"{helper}({items}{''.join(f', {text}' for text, _ in outside.values())})", Type("list", type)

    def _call(self, node: ast.Call, scope: Scope) -> tuple[str, Type]:
        match node.func:
            case ast.Name(id=name) if name in scope.names:
                raise Unsupported(node, f"a call of the variable {name}")
            case ast.Name(id=name) if name in self.functions:
                function = self.functions[name]
                return self._arguments(
                    node, name, function.parameters, function.defaults, scope
                ), function.returns
            case ast.Name(id=name) if name in self.classes:
                made = self.classes[name]
                return self._arguments(node, name, made.fields, made.defaults, scope), Type(name)
            case ast.Name(id=name) if name in BUILTINS and len(node.args) == 1 and not node.keywords:
                return self._builtin(node, name, node.args[0], scope)
            case ast.Attribute(value=value, attr=name):
                text, type = self.expression(value, scope)
                method = self.classes[type.name].methods.get(name) if type.name in self.classes else None
                if method and not method.is_property:
                    parameters = dict(list(method.parameters.items())[1:])
                    return self._arguments(
                        node, method.name, parameters, method.defaults, scope, text
                    ), method.returns
        raise Unsupported(
            node, f"a call of {ast.unparse(node.func)}, which is not a function above this line"
        )

    def _arguments(
        self,
        node: ast.Call,
        name: str,
        parameters: dict[str, Type],
        defaults: dict[str, str],
        scope: Scope,
        own: str = "",
    ) -> str:
        given = dict(zip(parameters, node.args, strict=False))
        named = {each.arg: each.value for each in node.keywords if each.arg is not None}
        wrong = len(node.args) > len(parameters) or len(named) < len(node.keywords)
        if wrong or named.keys() & given.keys() or named.keys() - parameters.keys():
            raise Unsupported(node, f"these arguments: {ast.unparse(node)}")
        given |= named
        texts = [own] if own else []
        for each, type in parameters.items():
            if each not in given and each not in defaults:
                raise Unsupported(node, f"{ast.unparse(node)} without {each}")
            texts.append(self.fit(given[each], scope, type) if each in given else defaults[each])
        return f"{name}({', '.join(texts)})"

    def _builtin(self, node: ast.Call, name: str, argument: ast.expr, scope: Scope) -> tuple[str, Type]:
        if name in ("all", "any"):
            if not isinstance(argument, ast.GeneratorExp | ast.ListComp):
                raise Unsupported(node, f"{name} without a loop inside")
            items, _, each, inner, condition = self._loop(argument, scope)
            text = self.fit(argument.elt, inner, BOOL)
            # The list is named first: inside the quantifier, its text could mean another variable.
            start = f"(var items' := {items}; "
            if name == "all":
                return f"{start}forall {each} :: {each} in items' && {condition} ==> {text})", BOOL
            return f"{start}exists {each} :: {each} in items' && {condition} && {text})", BOOL
        if isinstance(argument, ast.GeneratorExp) and name == "sum":
            text, type = self._list(argument, scope)
        else:
            text, type = self.expression(argument, scope)
        if type.name not in ("list", "tuple") or (name == "sum" and type.of not in (INT, None)):
            raise Unsupported(node, f"{name} of {type.dafny()}")
        return (f"|{text}|" if name == "len" else f"Sum({text})"), INT

    # ---------- Names ----------

    def _new_name(self, node: ast.AST, name: str) -> None:
        self._name(node, name)
        if name in self.names or hasattr(builtins, name) or name == "dataclass":
            raise Unsupported(node, f"a second meaning for {name}")
        self.names.add(name)

    def _own_name(self, node: ast.AST, name: str) -> None:
        """A name inside a class or function. It may not hide another, which would change what a line means."""
        self._name(node, name)
        if name in self.top_level or name in BUILTINS:
            raise Unsupported(node, f"{name}, which already means something else")

    def _name(self, node: ast.AST, name: str) -> None:
        if name in TAKEN or name.startswith("_") or not name.isascii():
            raise Unsupported(node, f"the name {name}, which Dafny cannot use; choose another")


def facts(test: ast.expr, answer: bool) -> set[str]:
    """What is certainly not None when the test has this answer. Only a hint: Dafny proves every use of it."""
    match test:
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            return facts(operand, not answer)
        case ast.BoolOp(op=operator, values=values) if isinstance(operator, ast.And) == answer:
            return set().union(*(facts(value, answer) for value in values))
        case ast.Compare(left=left, ops=[operator], comparators=[right]) if _is_none(right):
            path = _path(left)
            if path and isinstance(operator, ast.IsNot | ast.NotEq if answer else ast.Is | ast.Eq):
                return {path}
    return set()


def _followed(branch: list[ast.stmt], rest: list[ast.stmt]) -> list[ast.stmt]:
    return branch if branch and _returns(branch[-1]) else [*branch, *rest]


def _returns(last: ast.stmt) -> bool:
    if isinstance(last, ast.If):
        return bool(last.orelse) and _returns(last.body[-1]) and _returns(last.orelse[-1])
    return isinstance(last, ast.Return)


def _path(node: ast.expr) -> str:
    """`look.price` for such a chain of names, otherwise nothing."""
    base = node
    while isinstance(base, ast.Attribute):
        base = base.value
    return ast.unparse(node) if isinstance(base, ast.Name) else ""


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _is_docstring(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _defined(node: ast.stmt) -> str | None:
    match node:
        case ast.FunctionDef(name=name) | ast.ClassDef(name=name):
            return name
        case ast.Assign(targets=[ast.Name(id=name)]) | ast.AnnAssign(target=ast.Name(id=name)):
            return name
    return None


def _what(node: ast.AST) -> str:
    return f"`{node.__class__.__name__}`"
