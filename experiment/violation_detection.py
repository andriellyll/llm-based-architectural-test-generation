"""Violation detection: run the generated ArchUnit tests against the real projects.

For every row of results/valid_tests_for_violation_detection.csv:
  1. resolve the commits of the review comment's PR (GitHub API)
  2. check out the repository at the snapshot of the chosen --snapshot mode
     (default: the PR's merge commit, i.e. the code after the review); clones are
     kept for later phases
  3. compile the module that contains the commented file (+ its upstream modules)
  4. compile the generated test with ArchUnit and run it with the project classes
     on the classpath

Usage:
  python experiment/violation_detection.py resolve
  python experiment/violation_detection.py run --repos apache/ozone hibernate/hibernate-orm
  python experiment/violation_detection.py run --snapshot comment --repos apache/ozone
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import time
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import dotenv
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
dotenv.load_dotenv(ROOT / ".env")

INPUT_CSV = ROOT / "results" / "valid_tests_for_violation_detection.csv"
COMMITS_CSV = ROOT / "results" / "vd_commits.csv"
LOG_DIR = ROOT / "results" / "violation_detection_logs"
LIB_DIR = ROOT / "experiment" / "lib"

WORKSPACE = Path(r"C:\Users\andri\mestrado\vd-workspace")
REPOS_DIR = WORKSPACE / "repos"
TESTS_DIR = WORKSPACE / "tests"
JDK_RUN = Path(r"C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot")

MAVEN_NEW = "mvn.cmd" if os.name == "nt" else "mvn"
# Maven 3.9 resolves newer default plugin versions (e.g. antrun 3.x) that break old poms
MAVEN_OLD = str(WORKSPACE / "tools" / "apache-maven-3.6.3" / "bin" / ("mvn.cmd" if os.name == "nt" else "mvn"))

# Extra build args for snapshots whose build cannot be reproduced as-is
# (typically SNAPSHOT dependencies that were removed from snapshot repositories).
# Key: (repository, sha prefix or "*")
BUILD_OVERRIDES: dict[tuple[str, str], list[str]] = {}

# Snapshot to run each test on, by mode; the first reachable commit is used.
#   merge:   code after the review (merge commit; only for merged PRs) - default
#   head:    last commit of the PR branch
#   comment: code the reviewer was looking at
SNAPSHOT_MODES = {
    "merge": ("merge_commit_sha", "commit_id", "original_commit_id", "base_sha"),
    "head": ("commit_id", "original_commit_id", "base_sha"),
    "comment": ("original_commit_id", "commit_id", "base_sha"),
}
DEFAULT_SNAPSHOT = "merge"


def results_paths(mode: str) -> tuple[Path, Path]:
    """(jsonl, csv) of a snapshot mode; 'comment' keeps the names of the first runs."""
    suffix = "" if mode == "comment" else f"_{mode}"
    return (ROOT / "results" / f"violation_detection_results{suffix}.jsonl",
            ROOT / "results" / f"violation_detection_results{suffix}.csv")


BUILD_TIMEOUT = 60 * 60
TEST_TIMEOUT = 5 * 60
DETAIL_MAX = 1500


# ---------------------------------------------------------------------------
# Step 0: resolve commits
# ---------------------------------------------------------------------------

def _gh(url: str) -> dict | None:
    headers = {"Accept": "application/vnd.github.v3+json"}
    if token := os.getenv("GITHUB_TOKEN"):
        headers["Authorization"] = f"token {token}"
    try:
        with urlopen(Request(url, headers=headers), timeout=30) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as e:
        if e.code in (404, 410, 451):
            return None
        raise


def resolve_commits() -> None:
    df = pd.read_csv(INPUT_CSV)
    done = pd.read_csv(COMMITS_CSV) if COMMITS_CSV.exists() else pd.DataFrame()
    # rows resolved before the 'merged' column existed are fetched again
    known = set(done.comment_url[done.merged.notna()]) if "merged" in done else set()
    rows = [r for r in done.to_dict("records") if r["comment_url"] in known]
    for url in df.comment_url.unique():
        if url in known:
            continue
        m = re.match(r"https://github.com/([^/]+)/([^/]+)/pull/(\d+)#discussion_r(\d+)", url)
        owner, repo, pr, cid = m.groups()
        c = _gh(f"https://api.github.com/repos/{owner}/{repo}/pulls/comments/{cid}") or {}
        p = _gh(f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr}") or {}
        rows.append({
            "comment_url": url,
            "repository": f"{owner}/{repo}",
            "pr_number": int(pr),
            "original_commit_id": c.get("original_commit_id"),
            "commit_id": c.get("commit_id"),
            "base_sha": (p.get("base") or {}).get("sha"),
            # for unmerged PRs this is a temporary test merge, usually gone: never used
            "merge_commit_sha": p.get("merge_commit_sha"),
            "merged": bool(p.get("merged_at")) if p else None,
            "merged_at": p.get("merged_at"),
            "comment_created_at": c.get("created_at"),
        })
        pd.DataFrame(rows).to_csv(COMMITS_CSV, index=False)
    out = pd.DataFrame(rows)
    print(f"{len(out)} comments; missing original_commit_id: {out.original_commit_id.isna().sum()}; "
          f"merged PRs: {out.merged.fillna(False).astype(bool).sum()}")


# ---------------------------------------------------------------------------
# Step 1: checkout
# ---------------------------------------------------------------------------

def _run(cmd: list[str], cwd: Path | None = None, env: dict | None = None,
         timeout: int | None = None, log: Path | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        out, code = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        out = f"{e.stdout or ''}{e.stderr or ''}\nTIMEOUT after {timeout}s"
        code = -1
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(f"$ {' '.join(cmd)}\n(cwd={cwd})\n\n{out}", encoding="utf-8")
    return code, out


def _git(repo_dir: Path, *args: str) -> tuple[int, str]:
    return _run(["git", "-c", "advice.detachedHead=false", *args], cwd=repo_dir, timeout=1800)


def ensure_clone(repository: str) -> Path:
    repo_dir = REPOS_DIR / repository.replace("/", "__")
    if not (repo_dir / ".git").exists():
        REPOS_DIR.mkdir(parents=True, exist_ok=True)
        code, out = _run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout",
                          f"https://github.com/{repository}.git", str(repo_dir)], timeout=3600)
        if code != 0:
            raise RuntimeError(f"clone failed: {out[-500:]}")
    return repo_dir


def _has_commit(repo_dir: Path, sha: str) -> bool:
    # --no-lazy-fetch style check: rev-list on a missing commit fails fast
    return _git(repo_dir, "rev-list", "-n", "1", "--no-walk", sha)[0] == 0


def checkout(repo_dir: Path, c: dict, mode: str = DEFAULT_SNAPSHOT) -> tuple[str, str, Path]:
    """Check out the first reachable snapshot of the mode; returns (sha, kind, work_dir)."""
    _git(repo_dir, "fetch", "-q", "origin", f"+refs/pull/{c['pr_number']}/head:refs/pr/{c['pr_number']}")
    for kind in SNAPSHOT_MODES[mode]:
        sha = c.get(kind)
        if not isinstance(sha, str) or (kind == "merge_commit_sha" and str(c.get("merged")) != "True"):
            continue
        if not _has_commit(repo_dir, sha) and _git(repo_dir, "fetch", "-q", "origin", sha)[0] != 0:
            continue
        # wipe build outputs of the previous snapshot so they never leak into the classpath
        _git(repo_dir, "clean", "-fdxq")
        _git(repo_dir, "reset", "-q", "--hard")
        code, out = _git(repo_dir, "checkout", "-q", "-f", sha)
        if code == 0:
            return sha, kind, repo_dir
        if "invalid path" in out:
            return sha, kind, export_snapshot(repo_dir, sha)
    raise RuntimeError(f"no reachable snapshot ({' / '.join(SNAPSHOT_MODES[mode])})")


def export_snapshot(repo_dir: Path, sha: str) -> Path:
    """Extract a snapshot from GitHub's tarball, skipping file names that are illegal on Windows.

    Used when Git for Windows refuses the tree (e.g. test fixtures named 'a:b'), which
    also rules out `git archive`; the snapshot directory is kept for later phases.
    """
    dest = repo_dir.parent / f"{repo_dir.name}@{sha[:10]}"
    # extended-length prefix: some test fixtures exceed Windows' 260-char MAX_PATH
    long_dest = f"\\\\?\\{dest}" if os.name == "nt" else str(dest)
    if dest.exists():
        # previous build outputs must not leak into the classpath; git packs are read-only
        shutil.rmtree(long_dest, onerror=lambda f, p, e: (os.chmod(p, stat.S_IWRITE), f(p)))
    dest.mkdir(parents=True)
    tar_path = dest.parent / f"{dest.name}.tar.gz"
    origin = _git(repo_dir, "remote", "get-url", "origin")[1].strip()
    repository = re.search(r"github\.com/(.+?)(?:\.git)?$", origin).group(1)
    headers = {"Authorization": f"token {t}"} if (t := os.getenv("GITHUB_TOKEN")) else {}
    req = Request(f"https://codeload.github.com/{repository}/tar.gz/{sha}", headers=headers)
    with urlopen(req, timeout=600) as resp, tar_path.open("wb") as f:
        shutil.copyfileobj(resp, f)
    with tarfile.open(tar_path) as tar:
        members = []
        for m in tar.getmembers():
            _, _, rel = m.name.partition("/")  # strip the '<repo>-<sha>/' prefix
            if rel and not re.search(r'[:*?"<>|]', rel):
                m.name = rel
                members.append(m)
        tar.extractall(long_dest, members=members, filter="data")
    tar_path.unlink()
    # some build plugins (version/commit-id plugins) require the sources to be a git repository
    ident = ["-c", "user.name=vd", "-c", "user.email=vd@localhost", "-c", "core.autocrlf=false",
             "-c", "core.longpaths=true"]
    # (plus the usual upstream refs, e.g. for spotless' ratchetFrom 'origin/develop')
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", f"snapshot {sha}"],
                 *(["update-ref", f"refs/remotes/origin/{b}", "HEAD"] for b in ("develop", "main", "master"))):
        _run(["git", *ident, *args], cwd=dest, timeout=1800)
    return dest


# ---------------------------------------------------------------------------
# Step 2: build
# ---------------------------------------------------------------------------

def _jdk(version: int) -> Path | None:
    if version == 21:
        return JDK_RUN
    pat = "jdk8*" if version == 8 else f"jdk-{version}*"
    return next((WORKSPACE / "jdks").glob(pat), None)


def _env(jdk: Path) -> dict:
    env = dict(os.environ)
    env["JAVA_HOME"] = str(jdk)
    # protoc 2.5.0: native compiler expected on PATH by Hadoop-derived builds (hadoop-maven-plugins)
    env["PATH"] = os.pathsep.join([str(jdk / "bin"), str(WORKSPACE / "tools" / "protoc-2.5.0"), env["PATH"]])
    env["GRADLE_OPTS"] = "-Dorg.gradle.daemon=false"
    env["ANDROID_HOME"] = env["ANDROID_SDK_ROOT"] = str(WORKSPACE / "android-sdk")
    return env


def _module_dir(repo_dir: Path, file_path: str, build_files: tuple[str, ...]) -> Path:
    """Nearest ancestor of the commented file that has its own build file."""
    d = (repo_dir / file_path).parent
    while d != repo_dir and d.is_relative_to(repo_dir):
        if any((d / b).exists() for b in build_files):
            return d
        d = d.parent
    return repo_dir


def _is_android(module_dir: Path) -> bool:
    build_file = next((module_dir / b for b in ("build.gradle", "build.gradle.kts")
                       if (module_dir / b).exists()), None)
    return bool(build_file) and re.search(r"com\.android\.(library|application)|android\s*\{",
                                          build_file.read_text("utf-8", "replace")) is not None


def _gradle_version(repo_dir: Path) -> tuple[int, int]:
    props = repo_dir / "gradle" / "wrapper" / "gradle-wrapper.properties"
    m = re.search(r"gradle-(\d+)\.(\d+)", props.read_text()) if props.exists() else None
    return (int(m.group(1)), int(m.group(2))) if m else (8, 5)


def _maven_target(repo_dir: Path) -> int:
    txt = (repo_dir / "pom.xml").read_text(encoding="utf-8", errors="replace")
    m = re.search(r"<(?:maven\.compiler\.(?:release|source|target)|javac\.version|java\.version|"
                  r"jdk\.version|release)>(?:1\.)?(\d+)<", txt)
    return int(m.group(1)) if m else 8


def _overrides(repository: str, sha: str) -> list[str]:
    return [a for (repo, pref), args in BUILD_OVERRIDES.items()
            if repo == repository and (pref == "*" or sha.startswith(pref)) for a in args]


def build(repo_dir: Path, file_path: str, log_prefix: Path, extra: list[str],
          test_jars: bool = False) -> tuple[bool, str, str]:
    """Compile the module containing file_path. Returns (ok, short_message, last_output)."""
    is_test = "/src/test/" in f"/{file_path}"
    attempts: list[tuple[int, list[str]]] = []
    mod = _module_dir(repo_dir, file_path, ("build.gradle", "build.gradle.kts"))
    # nearest wrapper above the module: some repos hold several independent Gradle builds
    gradle_root = next((d for d in (mod, *mod.parents) if (d / "gradlew").exists()
                        and d.is_relative_to(repo_dir)), repo_dir)
    gradlew = gradle_root / ("gradlew.bat" if os.name == "nt" else "gradlew")
    if gradlew.exists() or mod != repo_dir or (repo_dir / "build.gradle").exists() \
            or (repo_dir / "build.gradle.kts").exists():
        major, minor = _gradle_version(gradle_root)
        if (major, minor) >= (8, 5):
            jdks = [17, 21]
        elif (major, minor) >= (7, 3):
            jdks = [17, 11]
        elif major >= 5:
            jdks = [11, 8]
        else:
            jdks = [8, 11]
        installations = ",".join(str(j) for v in (8, 11, 17, 21) if (j := _jdk(v)))
        if _is_android(mod):  # Android modules have no 'classes' task
            task = "compileDebugUnitTestJavaWithJavac" if is_test else "compileDebugJavaWithJavac"
        else:
            task = "testClasses" if is_test else "classes"
        cmd = [str(gradlew) if gradlew.exists() else "gradle", "-q", "-p", str(mod), task,
               "-x", "test", "--no-daemon", "--console=plain", "--no-build-cache",
               "--init-script", str(ROOT / "experiment" / "vd_init.gradle"),
               f"-Porg.gradle.java.installations.paths={installations}",
               "-Porg.gradle.java.installations.auto-download=false", *extra]
        attempts = [(v, cmd) for v in jdks]
    elif (repo_dir / "pom.xml").exists():
        gradle_root = repo_dir
        mod = _module_dir(repo_dir, file_path, ("pom.xml",))
        target = _maven_target(repo_dir)
        jdks = [8, 11, 17] if target <= 8 else [11, 17] if target <= 11 else [17, 21]
        mavens = [MAVEN_OLD, MAVEN_NEW] if target <= 8 else [MAVEN_NEW, MAVEN_OLD]
        # test-compile also when a module depends on a sibling's test-jar (resolved from the
        # reactor only after that phase); test classes stay off the ArchUnit classpath anyway
        goal = "test-compile" if is_test or test_jars else "compile"
        pl = [] if mod == repo_dir else ["-pl", mod.relative_to(repo_dir).as_posix(), "-am"]
        args = ["-B", "-q", "-U", *pl, goal, "-DskipTests",
                "-Dcheckstyle.skip", "-Drat.skip", "-Dspotbugs.skip", "-Denforcer.skip",
                "-Dmaven.javadoc.skip", "-Dfindbugs.skip", "-Dlicense.skip", "-Dspotless.check.skip",
                "-Dpmd.skip", "-Dcpd.skip", "-Djacoco.skip", "-Danimal.sniffer.skip",
                "-Dmaven.source.skip", "-Dgpg.skip", "-Dformatter.skip", "-Dimpsort.skip",
                "-Dmaven.gitcommitid.skip=true", *extra]
        attempts = [(v, [m, *args]) for v in jdks for m in mavens]
    else:
        return False, "no supported build system (gradle/maven)", ""

    last, out = "", ""
    attempts = [(v, cmd) for v, cmd in attempts if _jdk(v)]  # JDK 8 is optional
    for i, (v, cmd) in enumerate(attempts):
        t0 = time.time()
        code, out = _run(cmd, cwd=gradle_root, env=_env(_jdk(v)), timeout=BUILD_TIMEOUT,
                         log=Path(f"{log_prefix}_try{i}_jdk{v}.log"))
        tool = Path(cmd[0]).parent.parent.name if cmd[0] == MAVEN_OLD else Path(cmd[0]).stem
        if code == 0:
            return True, f"{tool} jdk{v} {time.time() - t0:.0f}s", out
        last = f"{tool} jdk{v}: " + _tail_error(out)
        if "Could not resolve dependencies" in out or "Could not find artifact" in out:
            break  # missing (snapshot) artifacts: another JDK/Maven will not help
    return False, last, out


def _version_key(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


@lru_cache(maxsize=256)
def _central_versions(group: str, artifact: str) -> tuple[str, ...]:
    url = f"https://repo1.maven.org/maven2/{group.replace('.', '/')}/{artifact}/maven-metadata.xml"
    try:
        with urlopen(url, timeout=30) as resp:
            xml = resp.read().decode()
    except (HTTPError, OSError):
        return ()
    return tuple(re.findall(r"<version>([^<]+)</version>", xml))


FINAL_VERSION = re.compile(r"[\d.]+(?:\.Final|\.RELEASE)?")


def _missing_artifacts(build_out: str) -> set[tuple[str, str, str]]:
    """(group, artifact, version) of dependencies Maven/Gradle could not download."""
    lines = [l for l in build_out.splitlines() if re.search(r"[Cc]ould not (?:find|resolve)|could not be resolved", l)]
    coords = re.findall(r"([a-zA-Z][\w.\-]*):([\w.\-]+):(?:jar:|pom:)?(?:tests:)?(\d[\w.\-+]*?)(?=[\s,.)]*(?:\s|$|,|\)))",
                        "\n".join(lines))
    return {c for c in coords if not FINAL_VERSION.fullmatch(c[2])}


def _nearest_release(group: str, artifact: str, version: str) -> str | None:
    """Smallest final version >= X.Y.Z of an unavailable X.Y.Z-<qualifier> on Maven Central."""
    base = _version_key(version.split("-")[0])
    finals = [v for v in _central_versions(group, artifact)
              if FINAL_VERSION.fullmatch(v) and _version_key(v) >= base]
    return min(finals, key=_version_key) if finals else None


def version_substitutions(repo_dir: Path, build_out: str, extra: list[str]) -> list[str]:
    """New build args replacing unavailable pre-release/SNAPSHOT dependencies by releases.

    Maven: -D<property>=<release> for versions defined through a pom property.
    Gradle: -Dvd.substitute=g:a=v;... applied by vd_init.gradle to every configuration.
    The project's own modules are built from source and never substituted.
    """
    gradle = not (repo_dir / "pom.xml").exists()
    props, modules = {}, {p.name for p in repo_dir.iterdir() if p.is_dir()}
    if not gradle:
        for pom in repo_dir.rglob("pom.xml"):
            txt = pom.read_text("utf-8", "replace")
            own = re.sub(r"<parent>.*?</parent>", "", txt, flags=re.S)
            if m := re.search(r"<artifactId>([^<]+)</artifactId>", own):
                modules.add(m.group(1))
            for name, value in re.findall(r"<([\w.\-]+)>([^<]+)</\1>", txt):
                if name != "version" and not FINAL_VERSION.fullmatch(value):
                    props.setdefault(value, name)
    current = " ".join(extra)
    new = []
    gradle_subs = dict(re.findall(r"([^;=\s]+)=([^;\s]+)", current.split("-Dvd.substitute=")[1])) \
        if "-Dvd.substitute=" in current else {}
    for group, artifact, version in sorted(_missing_artifacts(build_out)):
        if artifact in modules or not (release := _nearest_release(group, artifact, version)):
            continue
        if gradle:
            gradle_subs.setdefault(f"{group}:{artifact}", release)
        elif (prop := props.get(version)) and f"-D{prop}=" not in current + " ".join(new):
            new.append(f"-D{prop}={release}")
    if gradle and gradle_subs:
        arg = "-Dvd.substitute=" + ";".join(f"{k}={v}" for k, v in sorted(gradle_subs.items()))
        return [a for a in extra if not a.startswith("-Dvd.substitute=")] + [arg]
    return extra + new


def dependency_classpath(repo_dir: Path, file_path: str, build_msg: str, extra: list[str],
                         log_prefix: Path) -> list[str]:
    """Compile-classpath entries (dependency jars) of the module containing file_path."""
    m = re.search(r"jdk(\d+)", build_msg)
    jdk = _jdk(int(m.group(1))) if m else JDK_RUN
    cp_file = Path(f"{log_prefix}_classpath.txt")
    cp_file.parent.mkdir(parents=True, exist_ok=True)
    cp_file.unlink(missing_ok=True)
    if (repo_dir / "pom.xml").exists():
        mod = _module_dir(repo_dir, file_path, ("pom.xml",))
        pl = [] if mod == repo_dir else ["-pl", mod.relative_to(repo_dir).as_posix(), "-am"]
        # reactor siblings resolve to their target/classes; only the target module's file is read
        out_name = "vd-classpath.txt"
        cmd = [MAVEN_OLD if "apache-maven-3.6.3" in build_msg else MAVEN_NEW, "-B", "-q", *pl,
               "compile", "dependency:build-classpath", f"-Dmdep.outputFile={out_name}",
               "-DskipTests", "-Denforcer.skip", "-Dcheckstyle.skip", "-Drat.skip",
               "-Dmaven.gitcommitid.skip=true", *extra]
        _run(cmd, cwd=repo_dir, env=_env(jdk), timeout=BUILD_TIMEOUT, log=Path(f"{log_prefix}_classpath.log"))
        if (mod / out_name).exists():
            shutil.copy(mod / out_name, cp_file)
            entries = cp_file.read_text("utf-8").strip().split(os.pathsep)
            cp_file.write_text("\n".join(entries), "utf-8")
    else:
        mod = _module_dir(repo_dir, file_path, ("build.gradle", "build.gradle.kts"))
        gradle_root = next((d for d in (mod, *mod.parents) if (d / "gradlew").exists()
                            and d.is_relative_to(repo_dir)), repo_dir)
        gradlew = gradle_root / ("gradlew.bat" if os.name == "nt" else "gradlew")
        cmd = [str(gradlew) if gradlew.exists() else "gradle", "-q", "-p", str(mod), "vdClasspath",
               "--no-daemon", "--console=plain", "--no-build-cache",
               "--init-script", str(ROOT / "experiment" / "vd_init.gradle"), f"-Dvd.cpfile={cp_file}",
               *[a for a in extra if not a.startswith("-P")]]
        _run(cmd, cwd=gradle_root, env=_env(jdk), timeout=BUILD_TIMEOUT, log=Path(f"{log_prefix}_classpath.log"))
    if not cp_file.exists():
        return []
    entries = [e.strip() for e in cp_file.read_text("utf-8").splitlines() if e.strip()]
    # project modules are already provided through class_dirs()
    return [e for e in entries if Path(e).exists() and not Path(e).is_relative_to(repo_dir)]


def _tail_error(out: str) -> str:
    lines = [l.strip() for l in out.splitlines()
             if re.search(r"ERROR|error:|FAILURE|TIMEOUT|^\s*> ", l) and l.strip() != "[ERROR]"]
    return " | ".join(lines[:6])[:DETAIL_MAX] or out[-DETAIL_MAX:]


def class_dirs(repo_dir: Path, include_tests: bool) -> list[Path]:
    """Compiled production classes of the snapshot (plus test classes for test files)."""
    # Gradle writes to <buildDir>/classes/java/main, and some builds set buildDir = "target"
    # Android (AGP): intermediates/javac/<variant>/classes (AGP < 7) or
    # intermediates/javac/<variant>/compile<Variant>JavaWithJavac/classes (AGP >= 7)
    pats = ["**/target/classes", "**/classes/java/main", "**/classes/kotlin/main",
            "**/intermediates/javac/debug/classes", "**/intermediates/javac/debug/*/classes"]
    if include_tests:
        pats += ["**/target/test-classes", "**/classes/java/test",
                 "**/intermediates/javac/debugUnitTest/classes", "**/intermediates/javac/debugUnitTest/*/classes"]
    dirs = {p for pat in pats for p in repo_dir.glob(pat) if p.is_dir()}
    return sorted(d for d in dirs
                  if not (d / "java").is_dir()  # Gradle's target/classes parent, not a class root
                  and not any(BUILD_INFRA.fullmatch(part) for part in d.relative_to(repo_dir).parts))


# build tooling living inside the repo (its classes are not part of the project's architecture)
BUILD_INFRA = re.compile(r"buildSrc|build-?logic|.*build-?plugins?|gradle-?plugins?|node_modules|\..*",
                         re.IGNORECASE)


# ---------------------------------------------------------------------------
# Step 3: compile and run the generated test
# ---------------------------------------------------------------------------

def _lib_cp() -> list[str]:
    return [str(p) for p in sorted(LIB_DIR.glob("*.jar"))]


def _class_files_in(dirs: list[Path], package: str) -> int:
    rel = package.replace(".", os.sep)
    return sum(1 for d in dirs if (d / rel).is_dir() for _ in (d / rel).rglob("*.class"))


def _missing_imports(javac_out: str, dirs: list[Path], pkgs: list[str]) -> list[str]:
    """FQNs of project classes behind javac 'cannot find symbol: class X' errors.

    Only unambiguous matches are used: a single candidate, or a single candidate
    inside the packages the test imports.
    """
    names = set(re.findall(r"symbol:\s+class (\w+)", javac_out))
    found = []
    for name in sorted(names):
        cands = sorted({p.relative_to(d).with_suffix("").as_posix().replace("/", ".")
                        for d in dirs for p in d.rglob(f"{name}.class")})
        if len(cands) > 1:
            cands = [c for c in cands if any(c.startswith(p + ".") for p in pkgs)]
        if len(cands) == 1:
            found.append(cands[0])
    return found


def _compile_error_kind(javac_out: str) -> str:
    """'missing_project_class' (test references a class/package absent from the snapshot),
    'archunit_api' (wrong ArchUnit API usage), or both joined by '+'."""
    kinds = set()
    for err in re.split(r"\n(?=\S.*\.java:\d+: error:)", javac_out):
        if not re.search(r"error:", err):
            continue
        project = re.search(r"symbol:\s+class \w+|package [\w.]+ does not exist|location: package", err)
        kinds.add("missing_project_class" if project else "archunit_api")
    return "+".join(sorted(kinds))


def run_test(tid: str, code: str, dirs: list[Path], deps: list[str] = ()) -> dict:
    m = re.search(r"public\s+(?:final\s+)?class\s+(\w+)", code) or re.search(r"class\s+(\w+)", code)
    cls = m.group(1)
    work = TESTS_DIR / tid
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (work / f"{cls}.java").write_text(code, encoding="utf-8")
    # ArchUnit/JUnit first so that dependency jars never shadow them
    cp = os.pathsep.join(_lib_cp() + [str(d) for d in dirs] + list(deps))
    # argfile: with dependency jars the classpath exceeds Windows' command-line limit
    cp_arg = work / "cp.args"
    cp_arg.write_text(f'-cp "{cp}"'.replace("\\", "/"), encoding="utf-8")
    run_arg = work / "run.args"
    run_arg.write_text(f'-cp "{work}{os.pathsep}{cp}"'.replace("\\", "/"), encoding="utf-8")
    pkgs = re.findall(r"importPackages\s*\(([^)]*)\)", code)
    pkg_names = sorted({p for args in pkgs for p in re.findall(r'"([\w.]+)"', args)})
    n_files = sum(_class_files_in(dirs, p) for p in pkg_names)
    base = {"imported_packages": ";".join(pkg_names), "imported_class_files": n_files}

    javac = [str(JDK_RUN / "bin" / "javac"), "-nowarn", "-proc:none", "-encoding", "UTF-8",
             f"@{cp_arg}", "-d", str(work), str(work / f"{cls}.java")]
    code_c, out = _run(javac, timeout=TEST_TIMEOUT, log=LOG_DIR / "tests" / f"{tid}_javac.log")
    if code_c != 0 and (imports := _missing_imports(out, dirs, pkg_names)):
        # The generated test references project classes without importing them;
        # add the imports (the only change ever made to a generated test) and retry.
        code = "".join(f"import {fqn};\n" for fqn in imports) + code
        (work / f"{cls}.java").write_text(code, encoding="utf-8")
        base["test_adaptation"] = "added imports: " + ", ".join(imports)
        code_c, out = _run(javac, timeout=TEST_TIMEOUT, log=LOG_DIR / "tests" / f"{tid}_javac2.log")
    if code_c != 0:
        return {**base, "status": "test_compile_error", "compile_error_kind": _compile_error_kind(out),
                "violation_detail": _tail_error(out)}

    java = JDK_RUN / "bin" / "java"
    code_r, out = _run([str(java), "-Xmx3g", f"@{run_arg}", "org.junit.runner.JUnitCore", cls],
                       timeout=TEST_TIMEOUT, log=LOG_DIR / "tests" / f"{tid}_run.log")
    return {**base, **classify(code_r, out)}


def classify(code: int, out: str) -> dict:
    if code == -1:
        return {"status": "timeout", "violation_detail": "test timed out"}
    if code == 0 and re.search(r"^OK \(\d+ tests?\)", out, re.M):
        return {"status": "passed", "violation_detail": ""}
    detail = _failure_detail(out)
    if "failed to check any classes" in out:
        return {"status": "empty_should", "violation_detail": detail}
    if "Architecture Violation" in out:
        return {"status": "violated", "violation_detail": detail}
    return {"status": "runtime_error", "violation_detail": detail}


def _failure_detail(out: str) -> str:
    i = out.find("1) ")
    return re.sub(r"\s+", " ", out[i if i >= 0 else 0:])[:DETAIL_MAX]


VIOLATION = {"violated": "true", "passed": "false"}
# errors of the pipeline (not of the generated test): retried by --redo-errors
INFRA_ERRORS = {"checkout_error", "build_error", "timeout"}


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------



def test_id(comment_url: str, approach: str, model: str) -> str:
    """Stable id of a generated test (row positions change when the input CSV is regenerated)."""
    return hashlib.sha1(f"{comment_url}|{approach}|{model}".encode()).hexdigest()[:12]


def _load_input() -> pd.DataFrame:
    df = pd.read_csv(INPUT_CSV)
    df.insert(0, "test_id", [test_id(*k) for k in zip(df.comment_url, df.approach, df.model)])
    return df


def _load_done(mode: str) -> dict[str, dict]:
    jsonl = results_paths(mode)[0]
    if not jsonl.exists():
        return {}
    recs = [json.loads(l) for l in jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]
    return {r["test_id"]: r for r in recs}


def _save(rec: dict, mode: str) -> None:
    with results_paths(mode)[0].open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def run(repos: list[str] | None, redo_errors: bool, mode: str = DEFAULT_SNAPSHOT) -> None:
    df = _load_input()
    commits = pd.read_csv(COMMITS_CSV).set_index("comment_url").to_dict("index")
    done = _load_done(mode)
    if redo_errors:
        done = {k: v for k, v in done.items() if v["status"] not in INFRA_ERRORS}
    if repos:
        df = df[df.repository.isin(repos)]
    order = df.repository.value_counts().index
    for repository in order:
        rdf = df[(df.repository == repository) & ~df.test_id.isin(done)]
        if rdf.empty:
            continue
        print(f"\n=== {repository} ({len(rdf)} tests)", flush=True)
        try:
            repo_dir = ensure_clone(repository)
        except Exception as e:
            for r in rdf.itertuples():
                _record(r, {}, {"status": "checkout_error", "violation_detail": str(e)[:DETAIL_MAX]}, mode)
            continue
        for url, cdf in rdf.groupby("comment_url", sort=False):
            c = commits.get(url, {})
            snap = {}
            try:
                sha, kind, work_dir = checkout(repo_dir, {**c, "pr_number": int(re.search(r"/pull/(\d+)", url).group(1))},
                                            mode)
                snap = {"snapshot_sha": sha, "snapshot_kind": kind, "work_dir": str(work_dir)}
            except Exception as e:
                for r in cdf.itertuples():
                    _record(r, snap, {"status": "checkout_error", "violation_detail": str(e)[:DETAIL_MAX]}, mode)
                continue
            print(f"  {url} -> {kind} {sha[:10]} building...", flush=True)
            prefix = LOG_DIR / "builds" / f"{repository.replace('/', '__')}_{sha[:10]}"
            fp = cdf.file_path.iloc[0]
            ok, msg, out = build(work_dir, fp, prefix, [])
            test_jars, extra, notes = False, _overrides(repository, sha), []
            for _ in range(5):  # each retry fixes one more batch of unresolvable dependencies
                if ok:
                    break
                if re.search(r":jar:tests:[\w.\-]+-SNAPSHOT", out) and not test_jars:
                    test_jars = True
                    notes.append("test-compile for test-jars")
                elif (new_extra := version_substitutions(work_dir, out, extra)) != extra:
                    notes.append("prerelease->release " + " ".join(a for a in new_extra if a not in extra))
                    extra = new_extra
                elif extra and not notes:
                    notes.append("override " + " ".join(extra))
                else:
                    break
                ok, msg, out = build(work_dir, fp, Path(f"{prefix}_retry{len(notes)}"), extra, test_jars)
            msg = " | ".join(notes + [msg])
            snap["build_info"] = msg
            if not ok:
                print(f"    build_error: {msg[:200]}", flush=True)
                for r in cdf.itertuples():
                    _record(r, snap, {"status": "build_error", "violation_detail": msg}, mode)
                continue
            dirs = class_dirs(work_dir, include_tests="/src/test/" in f"/{fp}")
            deps = dependency_classpath(work_dir, fp, msg, extra, prefix)
            snap["dependency_jars"] = len(deps)
            print(f"    built ({msg}), {len(dirs)} class dirs, {len(deps)} dependency jars", flush=True)
            for r in cdf.itertuples():
                res = run_test(r.test_id, r.generated_test, dirs, deps)
                print(f"    {r.test_id} [{r.approach}/{r.model}]: {res['status']} "
                      f"(class files in imported pkgs: {res['imported_class_files']})", flush=True)
                _record(r, snap, res, mode)
    export(mode)


def _record(r, snap: dict, res: dict, mode: str) -> None:
    _save({"test_id": r.test_id, "snapshot_mode": mode, **snap, **res,
           "violation_detected": VIOLATION.get(res["status"], "error")}, mode)


def export(mode: str = DEFAULT_SNAPSHOT) -> None:
    df = _load_input()
    res = pd.DataFrame(list(_load_done(mode).values()))
    output_csv = results_paths(mode)[1]
    if res.empty:
        return
    out = df.merge(res, on="test_id", how="inner")
    if "compile_error_kind" not in out:
        out["compile_error_kind"] = None
    for i in out.index[(out.status == "test_compile_error") & out.compile_error_kind.isna()]:
        logs = sorted((LOG_DIR / "tests").glob(f"{out.at[i, 'test_id']}_javac*.log"))
        if logs:
            out.at[i, "compile_error_kind"] = _compile_error_kind(logs[-1].read_text("utf-8", "replace"))
    out.to_csv(output_csv, index=False)
    print(f"\n{len(out)} rows -> {output_csv}")
    print(out.groupby(["repository", "status"]).size().to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("resolve")
    p_run = sub.add_parser("run")
    p_run.add_argument("--repos", nargs="*")
    p_run.add_argument("--redo-errors", action="store_true")
    for p_sub in (p_run, sub.add_parser("export")):
        p_sub.add_argument("--snapshot", choices=list(SNAPSHOT_MODES), default=DEFAULT_SNAPSHOT)
    args = ap.parse_args()
    if args.cmd == "resolve":
        resolve_commits()
    elif args.cmd == "run":
        run(args.repos, args.redo_errors, args.snapshot)
    else:
        export(args.snapshot)
