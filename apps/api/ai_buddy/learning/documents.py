"""Validate the editor's JSON format, independently of the browser editor."""
from ..errors import AppError

EMPTY = {"type": "doc", "content": [{"type": "paragraph"}]}
BLOCKS = {"paragraph", "heading", "bulletList", "orderedList", "taskList", "blockquote", "codeBlock",
          "horizontalRule", "table", "blockMath"}
INLINE = {"text", "hardBreak", "inlineMath"}
CHILDREN = {
    "doc": BLOCKS, "blockquote": BLOCKS, "paragraph": INLINE, "heading": INLINE,
    "bulletList": {"listItem"}, "orderedList": {"listItem"}, "taskList": {"taskItem"},
    "listItem": BLOCKS, "taskItem": BLOCKS, "table": {"tableRow"}, "tableRow": {"tableCell", "tableHeader"},
    "tableCell": BLOCKS, "tableHeader": BLOCKS, "codeBlock": {"text"},
}
REQUIRED = {"doc", "blockquote", "bulletList", "orderedList", "taskList",
            "listItem", "taskItem", "table", "tableRow", "tableCell", "tableHeader"}
MARKS = {"bold", "italic", "strike", "underline", "highlight", "code"}
LANGUAGES = frozenset("text plaintext python javascript typescript sql bash json html css java c cpp rust go r".split())


def invalid():
    return AppError(422, "invalid_note", "The note contains an unsupported element or exceeds the editor limit.")


def clean_string(value, limit, *, empty=False):
    if not isinstance(value, str) or not (0 if empty else 1) <= len(value) <= limit or "\x00" in value:
        raise invalid()
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise invalid() from None
    return value


def attrs_for(kind, attrs):
    if not isinstance(attrs, dict):
        raise invalid()
    if kind in {"inlineMath", "blockMath"}:
        if set(attrs) != {"latex"}:
            raise invalid()
        return {"latex": clean_string(attrs["latex"], 1000)}
    if kind == "heading":
        level = attrs.get("level", 1)
        if set(attrs) - {"level"} or type(level) is not int or not 1 <= level <= 6:
            raise invalid()
        return {"level": level}
    if kind == "taskItem":
        if set(attrs) - {"checked"} or type(attrs.get("checked", False)) is not bool:
            raise invalid()
        return {"checked": attrs.get("checked", False)}
    if kind == "orderedList":
        start = attrs.get("start", 1)
        if set(attrs) - {"start", "type"} or attrs.get("type") is not None or type(start) is not int or not 1 <= start <= 9999:
            raise invalid()
        return {"start": start}
    if kind == "codeBlock":
        language = attrs.get("language")
        if set(attrs) - {"language"} or language is not None and (not isinstance(language, str) or language not in LANGUAGES):
            raise invalid()
        return {"language": language}
    if kind in {"tableCell", "tableHeader"}:
        if set(attrs) - {"colspan", "rowspan", "colwidth", "align"} or attrs.get("align") is not None:
            raise invalid()
        sizes = {key: attrs.get(key, 1) for key in ("colspan", "rowspan")}
        if any(type(value) is not int or not 1 <= value <= 12 for value in sizes.values()):
            raise invalid()
        widths = attrs.get("colwidth")
        if widths is not None and (not isinstance(widths, list) or len(widths) != sizes["colspan"]
                                   or any(type(width) is not int or not 0 <= width <= 1800 for width in widths)):
            raise invalid()
        return {**sizes, "colwidth": widths}
    if attrs:
        raise invalid()
    return {}


def document(value):
    count = 0
    byte_count = 0

    def visit(node, allowed, depth, parent=None):
        nonlocal count, byte_count
        count += 1
        if count > 3500 or depth > 20 or not isinstance(node, dict) or set(node) - {"type", "attrs", "content", "text", "marks"}:
            raise invalid()
        kind = node.get("type")
        if not isinstance(kind, str) or kind not in allowed:
            raise invalid()
        clean = {"type": kind}
        attrs = attrs_for(kind, node.get("attrs", {}))
        if attrs:
            clean["attrs"] = attrs
        if kind == "text":
            clean["text"] = clean_string(node.get("text"), 80000)
            byte_count += len(clean["text"].encode())
        elif "text" in node:
            raise invalid()
        if "latex" in attrs:
            byte_count += len(attrs["latex"].encode())
        if byte_count > 180000:
            raise invalid()
        marks = node.get("marks", [])
        if not isinstance(marks, list) or marks and (kind not in INLINE or len(marks) > 6 or parent == "codeBlock"):
            raise invalid()
        unique = set()
        for mark in marks:
            if not isinstance(mark, dict) or set(mark) - {"type", "attrs"}:
                raise invalid()
            name = mark.get("type")
            if not isinstance(name, str) or name not in MARKS or name in unique:
                raise invalid()
            if mark.get("attrs", {}) not in ({}, {"color": None} if name == "highlight" else {}):
                raise invalid()
            unique.add(name)
            clean.setdefault("marks", []).append({"type": name})
        children = node.get("content", [])
        if (not isinstance(children, list) or children and kind not in CHILDREN or kind in REQUIRED and not children
                or kind == "tableRow" and len(children) > 20 or kind == "table" and len(children) > 60):
            raise invalid()
        if children:
            clean["content"] = [visit(child, CHILDREN[kind], depth + 1, kind) for child in children]
            if kind in {"listItem", "taskItem"} and clean["content"][0]["type"] != "paragraph":
                raise invalid()
        return clean

    return visit(value, {"doc"}, 0)


def paragraph(text, kind="paragraph"):
    node = {"type": kind}
    if text:
        node["content"] = [{"type": "text", "text": text}]
    if kind == "heading":
        node["attrs"] = {"level": 2}
    return node
