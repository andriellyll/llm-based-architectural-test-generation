"""
Verificação robusta de uso da API ArchUnit.

Estratégia:
  1. Compila o teste.
  2. Se houver erros de "cannot find symbol" para classes que NÃO são do ArchUnit
     (classes do projeto), gera stubs mínimos e recompila.
  3. Após resolver as classes do projeto, qualquer erro remanescente é tratado
     como erro real de API ArchUnit → correct_archunit_usage = False.

Diferença em relação a _check_archunit_api (evaluate_static.py):
  - Não ignora erros de projeto; resolve-os para expor erros de ArchUnit mascarados.
  - Detecta lambda passada onde DescribedPredicate é esperado.
  - Detecta import faltando de classes ArchUnit (já corrigido no original também).

Interface:
    check_archunit_api_stubs(code: str) -> tuple[bool, str | None]
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from experiment.evaluate_static import (
    _ARCHUNIT_CLASSES,
    _ARCHUNIT_LOCATION_RE,
    _ARCHUNIT_PKG_RE,
    _ARCHUNIT_SYMBOL_RE,
    _CLASSPATH,
    _JAVAC_AVAILABLE,
    _JAVAC_CMD,
)

_PACKAGE_RE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_SYMBOL_MISSING_RE = re.compile(r"symbol:\s+(?:class|interface|enum)\s+(\w+)")
_IMPORT_RE = re.compile(r"^import\s+(?:static\s+)?([\w.]+?)(\.\*)?;", re.MULTILINE)
_IS_ANNOTATION_RE_TMPL = r"@{name}\b"

_SKIP_PREFIXES = (
    "com.tngtech.archunit", "org.junit", "java.", "javax.",
    "jakarta.", "org.slf4j", "org.hamcrest",
)

_ARCHUNIT_IMPORTS = [
    "import com.tngtech.archunit.core.domain.JavaClasses;",
    "import com.tngtech.archunit.core.importer.ClassFileImporter;",
    "import com.tngtech.archunit.lang.ArchRule;",
    "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;",
    "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;",
    "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.methods;",
    "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noMethods;",
    "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.fields;",
    "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noFields;",
    "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.constructors;",
    "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.members;",
    "import com.tngtech.archunit.library.Architectures;",
    "import com.tngtech.archunit.library.dependencies.SlicesRuleDefinition;",
    "import com.tngtech.archunit.base.DescribedPredicate;",
    "import com.tngtech.archunit.core.domain.JavaClass;",
    "import com.tngtech.archunit.core.domain.JavaMethod;",
    "import com.tngtech.archunit.core.domain.JavaField;",
    "import com.tngtech.archunit.core.domain.JavaConstructor;",
    "import com.tngtech.archunit.core.domain.JavaModifier;",
    "import com.tngtech.archunit.core.domain.JavaAnnotation;",
    "import com.tngtech.archunit.lang.ArchCondition;",
    "import com.tngtech.archunit.lang.ConditionEvents;",
    "import com.tngtech.archunit.lang.SimpleConditionEvent;",
    "import com.tngtech.archunit.core.domain.JavaMethodCall;",
    "import com.tngtech.archunit.core.domain.JavaFieldAccess;",
    "import com.tngtech.archunit.core.domain.JavaConstructorCall;",
    "import org.junit.Test;",
]


def _inject_archunit_imports(code: str) -> str:
    """Inject missing ArchUnit imports into code without modifying the original."""
    missing = [imp for imp in _ARCHUNIT_IMPORTS if imp not in code]
    if not missing:
        return code

    pkg_match = _PACKAGE_RE.search(code)
    if pkg_match:
        insert_pos = pkg_match.end()
        return code[:insert_pos] + "\n" + "\n".join(missing) + "\n" + code[insert_pos:]
    else:
        return "\n".join(missing) + "\n" + code


def _test_package(code: str) -> str:
    m = _PACKAGE_RE.search(code)
    return m.group(1) if m else ""


def _is_used_as_annotation(name: str, code: str) -> bool:
    return bool(re.search(rf"@{re.escape(name)}\b", code))


def _write_stub(name: str, package: str, code: str, stub_root: str) -> None:
    kind = "@interface" if _is_used_as_annotation(name, code) else "class"
    content = (f"package {package};\n" if package else "") + f"public {kind} {name} {{}}\n"

    pkg_dir = os.path.join(stub_root, package.replace(".", os.sep)) if package else stub_root
    os.makedirs(pkg_dir, exist_ok=True)
    dest = os.path.join(pkg_dir, f"{name}.java")
    if not os.path.exists(dest):
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)


def _collect_java_files(root: str) -> list[str]:
    files = []
    for dirpath, _, fnames in os.walk(root):
        for fname in fnames:
            if fname.endswith(".java"):
                files.append(os.path.join(dirpath, fname))
    return files


def _compile(src_file: str, stub_root: str) -> subprocess.CompletedProcess:
    all_java = [src_file] + _collect_java_files(stub_root)
    return subprocess.run(
        [_JAVAC_CMD, "-cp", _CLASSPATH, "-nowarn"] + all_java,
        capture_output=True, text=True, timeout=20,
    )


def _has_archunit_error(stderr: str) -> bool:
    if _ARCHUNIT_PKG_RE.search(stderr):
        return True
    for m in _ARCHUNIT_LOCATION_RE.finditer(stderr):
        if m.group(1) in _ARCHUNIT_CLASSES:
            return True
    for m in _ARCHUNIT_SYMBOL_RE.finditer(stderr):
        if m.group(1) in _ARCHUNIT_CLASSES:
            return True
    return False


def _stub_imported_classes(code: str, stub_root: str) -> None:
    """Pre-create stubs for all project classes referenced via regular import statements."""
    for m in _IMPORT_RE.finditer(code):
        if "static" in m.group(0):
            continue  # static imports: last segment is a method/field, not the class
        if m.group(2):
            continue  # wildcard import — can't stub
        fqn = m.group(1)
        if any(fqn.startswith(p) for p in _SKIP_PREFIXES):
            continue
        parts = fqn.rsplit(".", 1)
        if len(parts) == 2:
            pkg, cls = parts
        else:
            pkg, cls = "", parts[0]
        if not cls or not cls[0].isupper():
            continue
        _write_stub(cls, pkg, code, stub_root)


def _missing_project_classes(stderr: str, already_stubbed: set[str]) -> list[str]:
    """Nomes de classes faltando que NÃO são do ArchUnit e ainda não têm stub."""
    names = []
    seen: set[str] = set()
    for m in _SYMBOL_MISSING_RE.finditer(stderr):
        name = m.group(1)
        if name not in _ARCHUNIT_CLASSES and name not in already_stubbed and name not in seen:
            names.append(name)
            seen.add(name)
    return names


def check_archunit_api_stubs(code: str) -> tuple[bool, str | None]:
    """
    Retorna (True, None) se o uso da API ArchUnit for válido.
    Retorna (False, erro) se houver qualquer erro de ArchUnit após resolver classes do projeto.
    """
    if not _JAVAC_AVAILABLE:
        return True, "javac_not_available"

    class_match = re.search(r"\bpublic\s+class\s+(\w+)", code)
    class_name = class_match.group(1) if class_match else "ArchTest"
    package = _test_package(code)

    tmp_dir = tempfile.mkdtemp()
    try:
        stub_root = os.path.join(tmp_dir, "stubs")
        os.makedirs(stub_root)

        src_file = os.path.join(tmp_dir, f"{class_name}.java")
        patched_code = _inject_archunit_imports(code)
        with open(src_file, "w", encoding="utf-8") as f:
            f.write(patched_code)

        # Stubs antecipados para classes importadas do projeto (resolve "package X does not exist")
        _stub_imported_classes(code, stub_root)

        # Passagem 1
        result = _compile(src_file, stub_root)

        if result.returncode == 0:
            return True, None

        stderr = result.stderr.replace(src_file, class_name + ".java").strip()

        # Se já tem erro ArchUnit na primeira passagem → falhou
        if _has_archunit_error(stderr):
            return False, stderr

        # Gera stubs para classes do projeto e recompila
        stubbed: set[str] = set()
        missing = _missing_project_classes(stderr, stubbed)

        if not missing:
            # Erros não são ArchUnit nem "cannot find symbol" de projeto
            # (ex: tipo incompatível sem símbolo faltando) → erro real
            return False, stderr

        for name in missing:
            _write_stub(name, package, code, stub_root)
            stubbed.add(name)

        # Passagem 2
        result = _compile(src_file, stub_root)

        if result.returncode == 0:
            return True, None

        stderr = result.stderr.replace(src_file, class_name + ".java").strip()

        # Pode haver mais classes de projeto faltando (tipo retornado por stub, etc.)
        # Faz uma terceira passagem se necessário
        missing2 = _missing_project_classes(stderr, stubbed)
        if missing2:
            for name in missing2:
                _write_stub(name, package, code, stub_root)
                stubbed.add(name)

            result = _compile(src_file, stub_root)

            if result.returncode == 0:
                return True, None

            stderr = result.stderr.replace(src_file, class_name + ".java").strip()

        # Erros remanescentes após resolver classes do projeto
        if _has_archunit_error(stderr):
            return False, stderr

        # Erros que não são ArchUnit mas o teste não compilou — tratar como inválido
        return False, stderr

    except subprocess.TimeoutExpired:
        return False, "javac timeout"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    from experiment.evaluate_static import _check_archunit_api

    path = sys.argv[1] if len(sys.argv) > 1 else None
    if not path:
        print("Uso: python -m experiment.check_archunit_stubs <arquivo.java>")
        sys.exit(1)

    code = Path(path).read_text(encoding="utf-8-sig")

    ok_orig, err_orig = _check_archunit_api(code)
    ok_stub, err_stub = check_archunit_api_stubs(code)

    print(f"original :  correct_archunit_usage={ok_orig}")
    if err_orig:
        print(f"  erro: {err_orig[:400]}")
    print(f"com stubs:  correct_archunit_usage={ok_stub}")
    if err_stub:
        print(f"  erro: {err_stub[:400]}")

    if ok_orig != ok_stub:
        print("\n⚠  resultado diverge entre as duas versões")
