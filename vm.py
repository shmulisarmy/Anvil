from dataclasses import dataclass, field
from pathlib import Path
import sys

from ast_nodes import Type
from bytecode import AddOffset, CallFunctionWithParamStacSize, DereferenceInstruction, FunctionId, HeapPointer, PushLocalPointer, LinkedInstruction, LoadConstant, BinaryOperation, Jump, JumpIfZero, DiscardValue, AddUnionPadding, ReturnInstruction, Store
from heap import Constant, Heap
from linker import LinkedBuiltin
from utils import blue


@dataclass
class StackFrame:
    FrameStackStartLocation: int
    returnAddress: int|None


caught_heap_pointers: list[int] = []

@dataclass
class Vm:
    instructions: list[LinkedInstruction]
    instruction_pointer: int
    stack: list[Constant] = field(default_factory=list)
    heap: Heap = field(default_factory=Heap)
    builtins: dict[FunctionId, LinkedBuiltin] = field(default_factory=dict, kw_only=True)
    frame_sizes_by_start: dict[int, int] = field(default_factory=dict, kw_only=True)
    stackFrames: list[StackFrame] = field(default_factory=lambda: [StackFrame(
        0, None
    )])


    def run(self, *, trace: bool = False):
        while self.instruction_pointer < len(self.instructions):
            instruction = self.instructions[self.instruction_pointer]
            if trace:
                source = "<no source>"
                if span := instruction.span:
                    line, column = span.position(span.start)
                    source = f"{Path(span.filename).name}:{line}:{column} {span.text!r}"
                print(f"{self.instruction_pointer:04}  {source}  {blue(f'{instruction!r}')}  stack={self.stack}",
                      file=sys.stderr)
            next_ip = self.instruction_pointer + 1
            match instruction:
                case LoadConstant(value) if isinstance(value, int | Type):
                    self.stack.append(value)
                case AddUnionPadding(full_size, payload_size) if isinstance(payload_size, int) and 0 <= payload_size < full_size:
                    self.stack.extend([0] * (full_size - payload_size - 1))
                case CallFunctionWithParamStacSize(size):
                    target = self.stack.pop()
                    if not isinstance(target, int):
                        raise ValueError("Expected integer call target")
                    if target < 0:
                        builtin = self.builtins[-target - 1]
                        builtin.handler(builtin.type_arguments, self.stack, self.heap)
                    else:
                        self.stackFrames.append(StackFrame(len(self.stack) - size, next_ip))
                        self.stack.extend([0] * (self.frame_sizes_by_start[target] - size))
                        next_ip = target
                case DereferenceInstruction():
                    pointer = self.stack.pop()
                    if isinstance(pointer, HeapPointer):
                        self.stack.extend(self.heap[pointer.mem:pointer.mem+instruction.type])
                    else:
                        assert isinstance(pointer, int), f"{pointer = }"
                        self.stack.extend(self.stack[pointer:pointer+instruction.type])
                case AddOffset():
                    assert isinstance(self.stack[-1], (int,HeapPointer))
                    self.stack[-1]+=instruction.amount
                case PushLocalPointer():
                    self.stack.append(self.stackFrames[-1].FrameStackStartLocation+instruction.offset)
                case BinaryOperation(operator=op, function_id=None):
                    right = self.stack.pop()
                    left = self.stack.pop()
                    if not isinstance(left, int) or not isinstance(right, int):
                        raise NotImplementedError("Only integer binary operations are implemented")
                    match op:
                        case "+":
                            result = left + right
                        case "-":
                            result = left - right
                        case "*":
                            result = left * right
                        case "/":
                            result = left // right
                        case "%":
                            result = left % right
                        case "==":
                            result = int(left == right)
                        case "!=":
                            result = int(left != right)
                        case "<":
                            result = int(left < right)
                        case "<=":
                            result = int(left <= right)
                        case ">":
                            result = int(left > right)
                        case ">=":
                            result = int(left >= right)
                        case _:
                            raise NotImplementedError(f"Binary operator: {op}")
                    self.stack.append(result)
                case Jump(target) if isinstance(target, int): 
                    next_ip = target
                case JumpIfZero(target) if isinstance(target, int):
                    next_ip = target if self.stack.pop() == 0 else next_ip
                case DiscardValue(size) if 0 <= size <= len(self.stack):
                    del self.stack[len(self.stack) - size:]
                case Store(target_size, value_size) if isinstance(target_size, int) and isinstance(value_size, int):
                    assert value_size == target_size
                    if not 0 <= value_size <= target_size or len(self.stack) < value_size + 1:
                        raise ValueError("Invalid Store sizes or stack")
                    address_index = len(self.stack) - 1 - value_size
                    address = self.stack[address_index]
                    value = self.stack[address_index + 1:]
                    if isinstance(address, HeapPointer):
                        self.heap[address.mem:address.mem + value_size] = value
                    else:
                        if not isinstance(address, int) or not 0 <= address <= address_index - target_size:
                            raise ValueError(f"Invalid Store address {address = }")
                        self.stack[address:address + value_size] = value
                    del self.stack[address_index:]
                case ReturnInstruction(value_type=None):
                    raise
                case ReturnInstruction(value_type):
                    if value_type == None:
                        raise
                    v = self.stack[len(self.stack) - value_type:]
                    most_recent_frame = self.stackFrames.pop()
                    if trace and most_recent_frame.returnAddress is None:
                        print(f"{self.stack=}", file=sys.stderr)
                    del self.stack[most_recent_frame.FrameStackStartLocation:]
                    self.stack.extend(v)
                    if most_recent_frame.returnAddress == None:
                        return
                    next_ip = most_recent_frame.returnAddress
                    
                case _:
                    raise NotImplementedError(f"Instruction {self.instruction_pointer}: {instruction!r}")
            self.instruction_pointer = next_ip
