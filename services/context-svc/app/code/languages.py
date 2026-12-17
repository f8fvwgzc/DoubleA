"""Tree-sitter languages: file detection, parsers and the node types each grammar uses (R28)."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import PurePosixPath

lazy import tree_sitter as ts

EXT = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "tsx",
    ".go": "go", ".rs": "rust", ".java": "java",
}  # fmt: skip
NAMES = {"python": "Python", "javascript": "JavaScript", "typescript": "TypeScript", "tsx": "TypeScript (TSX)",
         "go": "Go", "rust": "Rust", "java": "Java"}  # fmt: skip
DOC_EXT = {".md", ".mdx", ".rst", ".txt", ".adoc"}
TEST_HINTS = ("test_", "_test.", ".test.", ".spec.", "/tests/", "/test/", "/__tests__/")


def language_of(path: str) -> str | None:
    return EXT.get(PurePosixPath(path).suffix.lower())


def is_test(path: str) -> bool:
    p = "/" + path.lower()
    return any(h in p for h in TEST_HINTS)


def is_doc(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in DOC_EXT


@lru_cache
def parser(lang: str) -> ts.Parser:
    import tree_sitter_go
    import tree_sitter_java
    import tree_sitter_javascript
    import tree_sitter_python
    import tree_sitter_rust
    import tree_sitter_typescript

    fn = {
        "python": tree_sitter_python.language,
        "javascript": tree_sitter_javascript.language,
        "typescript": tree_sitter_typescript.language_typescript,
        "tsx": tree_sitter_typescript.language_tsx,
        "go": tree_sitter_go.language,
        "rust": tree_sitter_rust.language,
        "java": tree_sitter_java.language,
    }[lang]
    return ts.Parser(ts.Language(fn()))


@dataclass(frozen=True)
class Spec:
    classes: frozenset[str]
    interfaces: frozenset[str]
    functions: frozenset[str]
    calls: frozenset[str]
    imports: frozenset[str]
    containers: frozenset[str]  # a function directly inside one of these is a method


def _s(*names: str) -> frozenset[str]:
    return frozenset(names)


_JS = Spec(
    classes=_s("class_declaration", "class", "abstract_class_declaration"),
    interfaces=_s("interface_declaration"),
    functions=_s("function_declaration", "generator_function_declaration", "method_definition",
                 "method_signature", "variable_declarator"),  # fmt: skip
    calls=_s("call_expression", "new_expression", "jsx_self_closing_element", "jsx_opening_element"),
    imports=_s("import_statement"),
    containers=_s("class_body", "interface_body", "object_type"),
)

SPECS = {
    "python": Spec(
        classes=_s("class_definition"), interfaces=_s(), functions=_s("function_definition"),
        calls=_s("call"), imports=_s("import_statement", "import_from_statement"), containers=_s("class_definition"),
    ),
    "javascript": _JS,
    "typescript": _JS,
    "tsx": _JS,
    "go": Spec(
        classes=_s(), interfaces=_s(), functions=_s("function_declaration", "method_declaration", "method_elem"),
        calls=_s("call_expression"), imports=_s("import_spec"), containers=_s("interface_type"),
    ),
    "rust": Spec(
        classes=_s("struct_item", "enum_item"), interfaces=_s("trait_item"),
        functions=_s("function_item", "function_signature_item"), calls=_s("call_expression"),
        imports=_s("use_declaration"), containers=_s("impl_item", "trait_item"),
    ),
    "java": Spec(
        classes=_s("class_declaration", "enum_declaration", "record_declaration"),
        interfaces=_s("interface_declaration"), functions=_s("method_declaration", "constructor_declaration"),
        calls=_s("method_invocation", "object_creation_expression"), imports=_s("import_declaration"),
        containers=_s("class_body", "interface_body", "enum_body"),
    ),
}  # fmt: skip
