from dataclasses import dataclass, field

from utils import highlight_range


@dataclass(frozen=True)
class SourceRange:
    filename: str
    source: str = field(repr=False)
    start: int
    end: int  # exclusive

    @property
    def text(self) -> str:
        return self.source[self.start:self.end]

    def position(self, offset: int) -> tuple[int, int]:
        line = self.source.count("\n", 0, offset) + 1
        column = offset - self.source.rfind("\n", 0, offset)
        return line, column


class SourceError(SyntaxError):
    def __init__(self, message: str, span: SourceRange | None):
        self.span = span
        if span is None:
            super().__init__(message)
            return
        line, column = span.position(span.start)
        start = span.start - column + 1
        text = span.source[start:].partition("\n")[0]
        super().__init__(message, (span.filename, line, column, text, *span.position(span.end)))

    def format(self, *, color: bool = False) -> str:
        span = self.span
        if span is None:
            return f"error: {self.msg}"
        label = highlight_range("error", 0, 5) if color else "error"
        lines = [f"{self.filename}:{self.lineno}:{self.offset}: {label}: {self.msg}"]
        start = span.start - self.offset + 1
        number = self.lineno
        width = len(str(self.end_lineno))
        while True:
            end = span.source.find("\n", start)
            if end == -1:
                end = len(span.source)
            text = span.source[start:end].expandtabs(4)
            left = len(span.source[start:max(start, span.start)].expandtabs(4))
            right = len(span.source[start:min(end, span.end)].expandtabs(4))
            marker = "^" * max(1, right - left)
            if color:
                text = highlight_range(text, left, right)
                marker = highlight_range(marker, 0, len(marker))
            lines.append(f"{number:>{width}} | {text}")
            lines.append(f"{' ' * width} | {' ' * left}{marker}")
            if end + 1 >= span.end:
                break
            start = end + 1
            number += 1
        return "\n".join(lines)
