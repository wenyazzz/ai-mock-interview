import difflib


def changed_code_lines(code: str, material_code: str) -> set[int]:
    changed: set[int] = set()
    for operation, _, _, start, end in difflib.SequenceMatcher(
        a=material_code.splitlines(), b=code.splitlines(), autojunk=False
    ).get_opcodes():
        if operation in ("insert", "replace"):
            changed.update(range(start + 1, end + 1))
    return changed
