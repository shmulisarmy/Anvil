"""Display stack IR with the original instruction indices and source statements."""

from dataclasses import fields
import json
from pathlib import Path
from urllib.parse import quote

import generic_ir as ir
from ast_nodes import (
    BuiltinType, ClassDecl, ClassType, FunctionDecl, MethodSignature, PointerType,
    Type, TypeRef, UnionType,
)
from formatter import Formatter


def format_ir(function: FunctionDecl,
              code: list[ir.GenericInstruction] | list[ir.ConcreteInstruction] | list[ir.SizedInstruction],
              *, color: bool = False, function_id: ir.FunctionId | None = None,
              type_arguments: tuple[Type, ...] = ()) -> str:
    fmt = Formatter(color=color)
    paint, type_ref = fmt.paint, fmt.type_ref
    labels = {op: paint(f"Label@{i}", "1;35") for i, op in enumerate(code) if isinstance(op, ir.Label)}

    def style(obj):
        match obj:
            case ir.Jump() | ir.JumpIfZero() | ir.ReturnInstruction():
                return "1;35"
            case ir.PushFunctionReference() | ir.CallFunctionWithParamStacSize():
                return "1;34"
            case ir.DeclareLocal() | ir.placeLocalVariableAbsolutePointerOnStack() | ir.PushLocalPointer():
                return "1;33"
            case ir.Store() | ir.LoadConstant():
                return "1;32"
            case ir.DereferenceInstruction() | ir.AddOffset() | ir.FieldOffset():
                return "1;36"
            case _:
                return "1"

    def type_args(args):
        return "[" + ", ".join(map(render, args)) + "]" if args else ""

    def render(value):
        match value:
            case ir.Label():
                return labels[value]
            case TypeRef():
                return type_ref(value)
            case BuiltinType(name):
                return paint(name, "36")
            case ClassType(cls, args):
                return paint(cls.name, "36") + type_args(args)
            case PointerType(target):
                return paint("pointer", "36") + type_args([target])
            case UnionType(members):
                return paint("union", "36") + type_args(members)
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
                        for f in fields(value) if f.repr
                        and (f.name != "function_id" or value.function_id is not None)]
                return name + "(" + ", ".join(args) + ")"

    width = max(3, len(str(len(code) - 1)))
    header = paint("IR  ", "1;36") + render(function) + type_args(type_arguments) + "()"
    if function_id is not None:
        header += paint(f"  function_id={function_id}", "33")
    detail = "builtin" if function.is_builtin else f"{len(code)} entries"
    lines = [header + paint(f"    {detail}", "2")]
    previous_line = None
    for index, op in enumerate(code):
        index_text = paint(f"{index:>{width}}", "2")
        if op.span:
            span = op.span
            path = Path(span.filename)
            number, column = span.position(span.start)
            location = paint(f"{path.name}:{number}", "90")
            if color and not path.name.startswith("<"):
                url = f"cursor://file{quote(str(path.absolute()))}:{number}:{column}"
                link = f"\033]8;;{url}\033\\"
                end_link = "\033]8;;\033\\"
                location = link + location + end_link
                index_text = link + index_text + end_link
            if previous_line != (path, number):
                start = span.start - column + 1
                end = span.source.find("\n", start)
                source = span.source[start:end if end >= 0 else None].strip()
                lines.extend(["", paint("  // ", "2") + location + "  " + source])
                previous_line = (path, number)
        lines.append(index_text + "  " + render(op))
    return "\n".join(lines)
