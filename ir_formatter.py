"""Display stack IR with the original instruction indices and source statements."""

from dataclasses import fields
import json
from pathlib import Path
from urllib.parse import quote

import generic_ir as ir
from ast_nodes import ClassDecl, FunctionDecl, MethodSignature, Statement, TypeRef
from formatter import Formatter


def format_ir(function: FunctionDecl, code: list[ir.GenericInstruction],
              statements: dict[int, Statement], *, color: bool = False) -> str:
    fmt = Formatter(color=color)
    paint, type_ref = fmt.paint, fmt.type_ref
    labels = {op: paint(f"Label@{i}", "1;35") for i, op in enumerate(code) if isinstance(op, ir.Label)}

    def style(obj):
        match obj:
            case ir.Jump() | ir.JumpIfZero() | ir.ReturnInstruction():
                return "1;35"
            case ir.PushFunctionReference() | ir.CallFunctionWithParamStacSize():
                return "1;34"
            case ir.DeclareLocal() | ir.placeLocalVariableAbsolutePointerOnStack():
                return "1;33"
            case ir.Store() | ir.LoadConstant():
                return "1;32"
            case ir.DereferenceInstruction() | ir.AddOffset() | ir.FieldOffset():
                return "1;36"
            case _:
                return "1"

    def render(value):
        match value:
            case ir.Label():
                return labels[value]
            case TypeRef():
                return type_ref(value)
            case FunctionDecl() | MethodSignature():
                owner = getattr(value, "parent_scope", None)
                name = (owner.name + "." if isinstance(owner, ClassDecl) else "") + value.name
                return paint(name, "1;34")
            case list():
                return "[" + ", ".join(map(render, value)) + "]"
            case tuple():
                return "(" + ", ".join(map(render, value)) + ("," if len(value) == 1 else "") + ")"
            case str():
                return paint(json.dumps(value, ensure_ascii=False), "32")
            case int() | None:
                return paint(str(value), "33")
            case _:
                name = paint(type(value).__name__, style(value))
                args = [paint(f.name + "=", "2") + render(getattr(value, f.name))
                        for f in fields(value) if f.repr]
                return name + "(" + ", ".join(args) + ")"

    width = max(3, len(str(len(code) - 1)))
    lines = [paint(f"IR  {function.name}()", "1;36") + paint(f"    {len(code)} entries", "2")]
    for index, op in enumerate(code):
        if index in statements:
            stmt = statements[index]
            location = ""
            if stmt.span:
                path = Path(stmt.span.filename)
                number, column = stmt.span.position(stmt.span.start)
                location = f"{path.name}:{number}"
                if color and not path.name.startswith("<"):
                    url = f"cursor://file{quote(str(path.absolute()))}:{number}:{column}"
                    location = f"\033]8;;{url}\033\\{paint(location, '90')}\033]8;;\033\\"
                location += "  "
            source = fmt.format(stmt).splitlines()[0]
            lines.extend(["", paint("  // ", "2") + location + source])
        lines.append(paint(f"{index:>{width}}  ", "2") + render(op))
    return "\n".join(lines)
