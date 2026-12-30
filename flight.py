"""Разбор React Flight (RSC) — формата, в котором магазин отдаёт готовую страницу."""
import json
import re

_REF = re.compile(r"^\$[L@]?([0-9a-f]+)((?::[^:]+)*)$")


def parse_rows(data: bytes) -> dict:
    rows, pos = {}, 0
    while pos < len(data):
        colon = data.find(b":", pos)
        if colon < 0:
            break
        key = data[pos:colon].strip().decode("ascii", "ignore")
        pos = colon + 1
        if data[pos:pos + 1] == b"T":  # текст с явной длиной в байтах
            comma = data.index(b",", pos)
            size = int(data[pos + 1:comma], 16)
            rows[key] = data[comma + 1:comma + 1 + size].decode("utf-8")
            pos = comma + 1 + size
            continue
        end = data.find(b"\n", pos)
        end = len(data) if end < 0 else end
        raw, pos = data[pos:end], end + 1
        if raw[:1] in b'[{"-0123456789tfn' and raw:
            try:
                rows[key] = json.loads(raw)
            except ValueError:
                pass
    return rows


class Tree:
    def __init__(self, data: bytes):
        self.rows = parse_rows(data)

    def deref(self, value, depth=0):
        """Разворачивает ссылки вида $L4e и $4d:props:children:2."""
        while isinstance(value, str) and value.startswith("$") and depth < 30:
            match = _REF.match(value)
            if not match or match[1] not in self.rows:
                return value
            value, depth = self.rows[match[1]], depth + 1
            for part in match[2].split(":")[1:]:
                value = self.deref(value, depth)
                if isinstance(value, list):
                    if part == "props" and value[:1] == ["$"]:
                        value = value[3]
                    elif part.isdigit() and int(part) < len(value):
                        value = value[int(part)]
                    else:
                        return None
                elif isinstance(value, dict):
                    value = value.get(part)
                else:
                    return None
        return value

    def props(self, node):
        """Свойства React-элемента либо None, если это не элемент."""
        node = self.deref(node)
        if isinstance(node, list) and len(node) >= 4 and node[0] == "$":
            props = self.deref(node[3])
            return props if isinstance(props, dict) else {}
        return None

    def walk(self, node, _seen=()):
        """Обходит элементы в порядке отображения: (props, цепочка предков)."""
        node = self.deref(node)
        if len(_seen) > 150:
            return
        props = self.props(node)
        if props is not None:
            yield props, _seen
            for value in props.values():
                if isinstance(value, (list, dict, str)):
                    yield from self.walk(value, _seen + (props,))
        elif isinstance(node, list):
            for child in node:
                yield from self.walk(child, _seen)
        elif isinstance(node, dict):
            for child in node.values():
                if isinstance(child, (list, dict, str)):
                    yield from self.walk(child, _seen)
