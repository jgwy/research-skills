"""Identify local bibliography files supplied as author inputs, not generated artifacts."""
from pathlib import Path
import re


def uncomment(text):
    # A percent sign starts a comment after an even number of backslashes.
    return '\n'.join(re.split(r'(?<!\\)(?:\\\\)*%', line, maxsplit=1)[0] for line in text.splitlines())


def supplied_bibliographies(project):
    root=Path(project).resolve()
    found=set()
    for source in root.rglob('*.tex'):
        text=uncomment(source.read_text(encoding='utf-8',errors='replace'))
        for name in re.findall(r'\\(?:input|include)\s*\{([^{}]+\.bbl)\}',text,re.I):
            # TeX starts at the project root. Also keep explicit local subproject inputs.
            for folder in (root,source.parent):
                path=(folder/name.strip()).resolve()
                if path.is_relative_to(root) and path.is_file():
                    found.add(path.relative_to(root))
    return sorted(found)


def literal_bibitems(project):
    keys=set()
    root=Path(project).resolve()
    files=[*root.rglob('*.tex'),*(root/name for name in supplied_bibliographies(root))]
    for source in files:
        text=uncomment(source.read_text(encoding='utf-8',errors='replace'))
        keys.update(re.findall(r'\\bibitem(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}',text))
    return keys
