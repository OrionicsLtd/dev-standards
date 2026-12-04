"""Find every simple command a Bash text would run, split the way the shell splits it."""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from . import wrappers

SEPARATORS = (";;", "&&", "||", "|&", ";", "|", "&", "(", ")", "\n")
REDIRECTS = ("<<<", "<<-", "&>>", "<<", ">>", ">|", "<>", "&>", ">&", "<&", ">", "<")
OPERATORS = tuple(sorted((*SEPARATORS, *REDIRECTS), key=len, reverse=True))
DUPLICATIONS = frozenset({">&", "<&"})
DESCRIPTOR = re.compile(r"[0-9]+|-")
DIGITS = re.compile(r"[0-9]+")
BRACES = frozenset({"{", "}"})
KEYWORDS = frozenset({"if", "then", "else", "elif", "do", "while", "until", "!"})
# Headers and closers that run nothing. `[[` tests run nothing either, so their words go unread.
NO_COMMAND = frozenset({"case", "esac", "for", "select", "fi", "done", "function", "[["})
DOUBLE_QUOTE_ESCAPES = frozenset('"\\$`\n')
# Characters after which an unquoted `#` starts a comment.
WORD_BREAKS = frozenset(" \t\n;&|()<>")
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([A-Za-z0-9_.-]+)\2")
# Private-use characters stand in for substitutions, so the lexer never sees their bodies.
PLACEHOLDER = re.compile("\ue000([0-9]+)\ue001")


@dataclass(frozen=True)
class Command:
    """One simple command: `argv` after unwrapping, and every word that could name a file
    (wrapper, argument and redirection-target words, but not nested command text)."""

    argv: tuple[str, ...]
    words: tuple[str, ...]


@dataclass(frozen=True)
class _Token:
    kind: str  # "word", "sep" or "redir"
    text: str


@dataclass(frozen=True)
class _Substitution:
    source: str
    body: str | None  # None for arithmetic, which runs nothing


@dataclass(frozen=True)
class _Piece:
    start: int
    end: int
    substitution: _Substitution | None = None
    paren: str = ""  # "(" or ")" when the piece is an unquoted parenthesis


def simple_commands(text: str) -> tuple[tuple[str, ...], ...]:
    """The argv of every simple command `text` would run; a ValueError if it can't be lexed."""
    return tuple(command.argv for command in parse(text) if command.argv)


def parse(text: str) -> tuple[Command, ...]:
    """Every command `text` would run, substitutions before the command that uses them."""
    flat, table = _substitute(strip_heredocs(text))
    commands: list[Command] = []
    for words, targets in _split(_tokens(flat)):
        for index in PLACEHOLDER.findall(" ".join((*words, *targets))):
            body = table[int(index)].body
            if body is not None:
                commands.extend(parse(body))
        commands.extend(from_words(_restore(words, table), _restore(targets, table)))
    return tuple(commands)


def from_words(words: Sequence[str], targets: Sequence[str] = ()) -> tuple[Command, ...]:
    """The commands one already-split simple command runs: itself, then any nested text."""
    words = tuple(words)
    while words and words[0] in KEYWORDS:
        words = words[1:]
    if words and words[0] in NO_COMMAND:
        return ()
    argv, nested = wrappers.unwrap(words)
    scanned = tuple(word for word in words if word not in nested)
    own = (Command(argv, (*scanned, *targets)),) if scanned or targets else ()
    return own + tuple(command for text in nested for command in parse(text))


def strip_heredocs(text: str) -> str:
    """`text` without heredoc bodies, which are data; a `<<` with no terminator keeps all."""
    lines = text.split("\n")
    kept: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        kept.append(line)
        index += 1
        for match in HEREDOC.finditer(line):
            if _in_single_quotes(line, match.start()):
                continue
            end = _terminator(lines, index, match.group(3), strip_tabs=bool(match.group(1)))
            if end is not None:
                index = end + 1
    return "\n".join(kept)


def _in_single_quotes(line: str, position: int) -> bool:
    single = double = escaped = False
    for char in line[:position]:
        if escaped:
            escaped = False
        elif char == "\\" and not single:
            escaped = True
        elif char == "'" and not double:
            single = not single
        elif char == '"' and not single:
            double = not double
    return single


def _terminator(lines: list[str], start: int, word: str, *, strip_tabs: bool) -> int | None:
    for index in range(start, len(lines)):
        if (lines[index].lstrip("\t") if strip_tabs else lines[index]) == word:
            return index
    return None


def _substitute(text: str) -> tuple[str, tuple[_Substitution, ...]]:
    """`text` with each top-level substitution replaced by a placeholder, and the table."""
    out: list[str] = []
    table: list[_Substitution] = []
    for piece in _pieces(text, 0):
        if piece.substitution is None:
            out.append(text[piece.start : piece.end])
        else:
            table.append(piece.substitution)
            out.append(f"\ue000{len(table) - 1}\ue001")
    return "".join(out), tuple(table)


def _pieces(text: str, start: int) -> Iterator[_Piece]:
    """`text` from `start` in pieces, quoted the way bash quotes it: nothing starts inside
    single quotes or a comment, while `$(` and backticks still do inside double quotes."""
    index, double, word_start = start, False, True
    while index < len(text):
        found = _substitution_at(text, index, double=double)
        if found is not None:
            yield found
            index, word_start = found.end, False
            continue
        char = text[index]
        if char == '"':
            double = not double
        if double or char in '"\\':
            piece = _Piece(index, index + (2 if char == "\\" else 1))
        else:
            piece = _unquoted_piece(text, index, word_start=word_start)
        yield piece
        index, word_start = piece.end, not double and char in WORD_BREAKS


def _unquoted_piece(text: str, index: int, *, word_start: bool) -> _Piece:
    """The piece at `index` outside double quotes, where a backslash is already handled."""
    char = text[index]
    if text.startswith("$$", index):
        return _Piece(index, index + 2)
    if char == "'" or text.startswith("$'", index):
        return _Piece(index, _single_quote_end(text, index))
    if char == "#" and word_start:
        newline = text.find("\n", index)
        return _Piece(index, len(text) if newline == -1 else newline)
    return _Piece(index, index + 1, paren=char if char in "()" else "")


def _substitution_at(text: str, index: int, *, double: bool) -> _Piece | None:
    if text.startswith("$(", index) or (not double and text.startswith(("<(", ">("), index)):
        end = _closing(text, index + 2, depth=1) + 1
        body = text[index + 2 : end - 1]
        # Bash reads `$((…))` as arithmetic only when its body is one `(…)` group;
        # `$((echo a) ; rm x)` is a command substitution that starts with a subshell.
        if text.startswith("$((", index) and _closing(body, 1, depth=1) == len(body) - 1:
            return _Piece(index, end, _Substitution(text[index:end], None))
        return _Piece(index, end, _Substitution(text[index:end], body))
    if text[index] == "`":
        end = _backtick_end(text, index + 1) + 1
        return _Piece(index, end, _Substitution(text[index:end], text[index + 1 : end - 1]))
    return None


def _single_quote_end(text: str, start: int) -> int:
    """The index after the `'\u2026'` or `$'\u2026'` string at `start`, or the end of an
    unterminated one, which the lexer rejects later. Only `$'\u2026'` lets a backslash escape
    its quote."""
    ansi = text.startswith("$'", start)
    index = start + (2 if ansi else 1)
    while index < len(text):
        if ansi and text[index] == "\\":
            index += 2
        elif text[index] == "'":
            return index + 1
        else:
            index += 1
    return len(text)


def _closing(text: str, start: int, depth: int) -> int:
    for piece in _pieces(text, start):
        depth += {"(": 1, ")": -1}.get(piece.paren, 0)
        if depth == 0:
            return piece.start
    raise ValueError("unterminated substitution")


def _escaped(text: str, index: int) -> bool:
    backslashes = len(text[:index]) - len(text[:index].rstrip("\\"))
    return backslashes % 2 == 1


def _backtick_end(text: str, start: int) -> int:
    for index in range(start, len(text)):
        if text[index] == "`" and not _escaped(text, index):
            return index
    raise ValueError("unterminated backtick")


def _restore(words: Sequence[str], table: tuple[_Substitution, ...]) -> tuple[str, ...]:
    return tuple(
        PLACEHOLDER.sub(lambda match: table[int(match.group(1))].source, word) for word in words
    )


def _tokens(text: str) -> list[_Token]:
    """Words, separators and redirection operators, with quotes and escapes resolved."""
    tokens: list[_Token] = []
    word: list[str] = []
    in_word = quoted = False

    def flush() -> None:
        nonlocal in_word, quoted
        if in_word:
            text_ = "".join(word)
            kind = "sep" if text_ in BRACES and not quoted else "word"
            tokens.append(_Token(kind, text_))
        word.clear()
        in_word = quoted = False

    index = 0
    while index < len(text):
        char = text[index]
        if text.startswith("\\\n", index):
            index += 2
        elif char == "\\":
            word.append(text[index + 1 : index + 2])
            in_word = quoted = True
            index += 2
        elif char in "'\"":
            end = _quote_end(text, index)
            word.append(_unquote(text[index + 1 : end], char))
            in_word = quoted = True
            index = end + 1
        elif char == "#" and not in_word:
            newline = text.find("\n", index)
            index = len(text) if newline == -1 else newline
        elif operator := next((op for op in OPERATORS if text.startswith(op, index)), None):
            if operator in REDIRECTS and not quoted and DIGITS.fullmatch("".join(word)):
                word.clear()
                in_word = False
            flush()
            tokens.append(_Token("redir" if operator in REDIRECTS else "sep", operator))
            index += len(operator)
        elif char in " \t":
            flush()
            index += 1
        else:
            word.append(char)
            in_word = True
            index += 1
    flush()
    return tokens


def _quote_end(text: str, start: int) -> int:
    if text[start] == "'":
        return text.index("'", start + 1)
    index = start + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
        elif text[index] == '"':
            return index
        else:
            index += 1
    raise ValueError("unterminated double quote")


def _unquote(body: str, quote: str) -> str:
    if quote == "'":
        return body
    out: list[str] = []
    index = 0
    while index < len(body):
        if body[index] == "\\" and body[index + 1 : index + 2] in DOUBLE_QUOTE_ESCAPES:
            out.append("" if body[index + 1] == "\n" else body[index + 1])
            index += 2
        else:
            out.append(body[index])
            index += 1
    return "".join(out)


def _split(tokens: list[_Token]) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Each simple command as (words, redirection targets)."""
    commands: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    words: list[str] = []
    targets: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.kind == "sep":
            if words or targets:
                commands.append((tuple(words), tuple(targets)))
            words, targets = [], []
        elif token.kind == "redir":
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            if following is None or following.kind != "word":
                raise ValueError(f"no target after {token.text}")
            if not (token.text in DUPLICATIONS and DESCRIPTOR.fullmatch(following.text)):
                targets.append(following.text)
            index += 1
        else:
            words.append(token.text)
        index += 1
    if words or targets:
        commands.append((tuple(words), tuple(targets)))
    return commands
