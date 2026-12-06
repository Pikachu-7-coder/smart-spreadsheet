"""Compact formula engine for SmartSheet Desktop. Standard library only."""

import datetime
import math
import random
import re


class CellError:
    def __init__(self, code):
        self.code = code

    def __str__(self):
        return self.code

    def __repr__(self):
        return self.code


EMPTY = object()
ERR_DIV0 = CellError("#DIV/0!")
ERR_VALUE = CellError("#VALUE!")
ERR_NAME = CellError("#NAME?")
ERR_REF = CellError("#REF!")
ERR_CIRC = CellError("#CIRC!")
ERR_ERROR = CellError("#ERROR!")

TOKEN_RE = re.compile(
    r'''\s+|
    "(?:[^"]|"")*"|
    \$?[A-Za-z]{1,3}\$?[0-9]+(?::\$?[A-Za-z]{1,3}\$?[0-9]+)?|
    [A-Za-z_][A-Za-z0-9_.]*|
    (?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|
    >=|<=|<>|[+\-*/^(),=<>]''',
    re.X,
)

REF_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]+)$")


def column_to_index(letters):
    value = 0
    for char in letters.upper():
        value = value * 26 + (ord(char) - 64)
    return value - 1


def index_to_column(index):
    value = index + 1
    text = ""
    while value > 0:
        value, remainder = divmod(value - 1, 26)
        text = chr(65 + remainder) + text
    return text


def parse_ref(text):
    match = REF_RE.match(text.strip())
    if not match:
        return None
    return int(match.group(2)) - 1, column_to_index(match.group(1))


def to_number(value):
    if value is EMPTY:
        return 0
    if isinstance(value, CellError):
        return value
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(value.strip())
        except Exception:
            return ERR_VALUE
    return ERR_VALUE


def to_text(value):
    if value is EMPTY:
        return ""
    if isinstance(value, CellError):
        return value.code
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def flatten(values):
    out = []
    for value in values:
        if isinstance(value, list):
            out.extend(value)
        else:
            out.append(value)
    return out


def serial_today():
    now = datetime.date.today()
    base = datetime.date(1899, 12, 30)
    return (now - base).days


def serial_now():
    now = datetime.datetime.now()
    base = datetime.datetime(1899, 12, 30)
    return (now - base).total_seconds() / 86400


class Parser:
    def __init__(self, tokens, sheet, stack):
        self.tokens = tokens
        self.sheet = sheet
        self.stack = stack
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self):
        token = self.peek()
        self.pos += 1
        return token

    def parse(self):
        value = self.compare()
        if self.peek() is not None:
            return ERR_ERROR
        return value

    def compare(self):
        left = self.addsub()
        while self.peek() in (">", "<", "=", "<=", ">=", "<>"):
            op = self.take()
            right = self.addsub()
            a, b = to_number(left), to_number(right)
            if isinstance(a, CellError):
                return a
            if isinstance(b, CellError):
                return b
            left = {
                ">": a > b, "<": a < b, "=": a == b,
                "<=": a <= b, ">=": a >= b, "<>": a != b,
            }[op]
        return left

    def addsub(self):
        value = self.muldiv()
        while self.peek() in ("+", "-"):
            op = self.take()
            right = self.muldiv()
            a, b = to_number(value), to_number(right)
            if isinstance(a, CellError):
                return a
            if isinstance(b, CellError):
                return b
            value = a + b if op == "+" else a - b
        return value

    def muldiv(self):
        value = self.power()
        while self.peek() in ("*", "/"):
            op = self.take()
            right = self.power()
            a, b = to_number(value), to_number(right)
            if isinstance(a, CellError):
                return a
            if isinstance(b, CellError):
                return b
            if op == "/" and b == 0:
                return ERR_DIV0
            value = a * b if op == "*" else a / b
        return value

    def power(self):
        value = self.unary()
        while self.peek() == "^":
            self.take()
            right = self.unary()
            a, b = to_number(value), to_number(right)
            if isinstance(a, CellError):
                return a
            if isinstance(b, CellError):
                return b
            try:
                value = a ** b
            except Exception:
                return ERR_VALUE
        return value

    def unary(self):
        if self.peek() in ("-", "+"):
            op = self.take()
            value = to_number(self.unary())
            if isinstance(value, CellError):
                return value
            return -value if op == "-" else value
        return self.primary()

    def primary(self):
        token = self.take()
        if token is None:
            return ERR_ERROR
        if token == "(":
            value = self.compare()
            if self.peek() == ")":
                self.take()
            return value
        if token.startswith('"'):
            return token[1:-1].replace('""', '"')
        if re.match(r"^[0-9.]", token) and not token[0].isalpha() and "$" not in token:
            try:
                number = float(token)
                return int(number) if number.is_integer() else number
            except Exception:
                return ERR_VALUE
        if ":" in token or (token[0].isalpha() and re.search(r"[0-9]", token)):
            return self.sheet.ref_value(token, self.stack)
        if self.peek() == "(":
            return self.function(token.upper())
        upper = token.upper()
        if upper == "TRUE":
            return True
        if upper == "FALSE":
            return False
        if upper == "PI":
            return math.pi
        return ERR_NAME

    def arguments(self):
        args = []
        if self.peek() == ")":
            self.take()
            return args
        while True:
            args.append(self.compare())
            if self.peek() == ",":
                self.take()
                continue
            if self.peek() == ")":
                self.take()
            break
        return args

    def function(self, name):
        self.take()
        args = self.arguments()
        return apply_function(name, args)


def apply_function(name, args):
    flat = flatten(args)

    if name == "NOW":
        return serial_now()
    if name == "TODAY":
        return serial_today()
    if name == "RAND":
        return random.random()
    if name == "RANDBETWEEN":
        low = to_number(args[0]) if args else 0
        high = to_number(args[1]) if len(args) > 1 else 1
        if isinstance(low, CellError):
            return low
        if isinstance(high, CellError):
            return high
        a, b = math.ceil(min(low, high)), math.floor(max(low, high))
        if a > b:
            return ERR_VALUE
        return random.randint(a, b)

    if name == "IF":
        cond = args[0] if args else False
        truthy = cond is True or (isinstance(cond, (int, float)) and cond != 0) or (
            isinstance(cond, str) and cond.upper() == "TRUE"
        )
        if truthy:
            return args[1] if len(args) > 1 else True
        return args[2] if len(args) > 2 else False

    if name in ("AND", "OR"):
        values = [v for v in flat if v is not EMPTY]
        result = all(bool(v) for v in values) if name == "AND" else any(bool(v) for v in values)
        return result

    if name == "NOT":
        return not bool(args[0]) if args else True

    texts = [to_text(value) for value in flat]
    if name in ("CONCAT", "CONCATENATE"):
        return "".join(texts)
    if name == "UPPER":
        return "".join(texts).upper()
    if name == "LOWER":
        return "".join(texts).lower()
    if name == "LEN":
        return len(texts[0]) if texts else 0
    if name == "LEFT":
        count = to_number(args[1]) if len(args) > 1 else 1
        if isinstance(count, CellError):
            return count
        return texts[0][:max(0, int(count))] if texts else ""
    if name == "RIGHT":
        count = to_number(args[1]) if len(args) > 1 else 1
        if isinstance(count, CellError):
            return count
        n = max(0, int(count))
        return texts[0][-n:] if texts and n else ""
    if name == "TRIM":
        return " ".join("".join(texts).split())

    numbers = []
    for value in flat:
        number = to_number(value)
        if isinstance(number, CellError):
            return number
        if value is not EMPTY and not isinstance(value, bool) and not (
            isinstance(value, str) and not value.strip()
        ):
            numbers.append(number)

    if name == "SUM":
        return sum(numbers)
    if name == "AVERAGE":
        return sum(numbers) / len(numbers) if numbers else ERR_DIV0
    if name in ("MIN", "MAX"):
        return (min(numbers) if name == "MIN" else max(numbers)) if numbers else 0
    if name == "PRODUCT":
        result = 1
        for number in numbers:
            result *= number
        return result
    if name == "COUNT":
        return len(numbers)
    if name == "COUNTA":
        return sum(1 for value in flat if value is not EMPTY and value != "")
    if name == "ABS":
        return abs(numbers[0]) if numbers else 0
    if name == "ROUND":
        if not numbers:
            return 0
        digits = int(numbers[1]) if len(numbers) > 1 else 0
        return round(numbers[0], digits)
    if name == "SQRT":
        return math.sqrt(numbers[0]) if numbers and numbers[0] >= 0 else ERR_VALUE

    return ERR_NAME


class Sheet:
    def __init__(self):
        self.cells = {}
        self.dynamic = {}
        self.cache = {}

    def set(self, row, col, text):
        key = (row, col)
        text = "" if text is None else str(text)
        if text:
            self.cells[key] = text
            self.dynamic.pop(key, None)
        else:
            self.cells.pop(key, None)
            self.dynamic.pop(key, None)
        self.cache.clear()

    def set_dynamic(self, row, col, text):
        key = (row, col)
        self.dynamic[key] = str(text)
        self.cache.clear()

    def raw(self, row, col):
        return self.cells.get((row, col), "")

    def recalc(self):
        self.cache.clear()

    def ref_value(self, text, stack):
        if ":" in text:
            first, last = text.split(":", 1)
            a, b = parse_ref(first), parse_ref(last)
            if not a or not b:
                return ERR_REF
            values = []
            for row in range(min(a[0], b[0]), max(a[0], b[0]) + 1):
                for col in range(min(a[1], b[1]), max(a[1], b[1]) + 1):
                    values.append(self.value(row, col, stack))
            return values
        ref = parse_ref(text)
        if not ref:
            return ERR_REF
        return self.value(ref[0], ref[1], stack)

    def value(self, row, col, stack=None):
        key = (row, col)
        if key in self.cache:
            return self.cache[key]
        stack = set() if stack is None else stack
        if key in stack:
            return ERR_CIRC
        stack.add(key)
        if key in self.dynamic:
            value = self.dynamic[key]
        else:
            raw = self.raw(row, col).strip()
            if raw.startswith("="):
                formula = raw[1:]
                tokens = TOKEN_RE.findall(formula)
                value = Parser(tokens, self, stack).parse() if tokens else EMPTY
            elif raw == "":
                value = EMPTY
            else:
                try:
                    number = float(raw)
                    value = int(number) if number.is_integer() else number
                except Exception:
                    value = raw
        stack.discard(key)
        self.cache[key] = value
        return value

    def display(self, row, col):
        value = self.value(row, col)
        if value is EMPTY:
            return ""
        return to_text(value)

    def bounds(self):
        rows = max((r for r, _ in self.cells), default=-1)
        cols = max((c for _, c in self.cells), default=-1)
        return rows + 1, cols + 1
