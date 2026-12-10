"""어떤 파일을 분석에 쓸지 정하고, 비밀값을 가린다."""
import re
from pathlib import PurePosixPath

# 제한값의 파일 수·크기를 세기 전에 빼는 폴더
VENDOR_DIRS = {"node_modules", ".git", "dist", "build"}
# 세기는 하지만 분석에는 쓰지 않는 폴더 (빌드 결과, 내려받은 패키지, 키 보관 폴더)
GENERATED_DIRS = {
    ".next", ".nuxt", ".output", ".svelte-kit", "out", "target", "coverage", "vendor",
    "__pycache__", ".venv", "venv", ".gradle", "Pods", "__MACOSX", ".ssh", ".aws",
}
LOCK_FILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "bun.lock", "poetry.lock",
    "Pipfile.lock", "uv.lock", "Cargo.lock", "Gemfile.lock", "composer.lock", "go.sum",
    "Podfile.lock", "pubspec.lock", "gradle.lockfile", "packages.lock.json",
}
SECRET_NAMES = {".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519", "credentials.json", "secrets.json"}
SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".tfstate", ".tfvars"}
BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".pdf", ".zip", ".gz", ".tar", ".7z",
    ".jar", ".war", ".class", ".exe", ".dll", ".so", ".dylib", ".o", ".a", ".bin", ".wasm", ".pyc",
    ".mp3", ".mp4", ".mov", ".wav", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".db", ".sqlite",
}
# 소스 파일 수에서 빼는 문서·데이터. 나머지 글자 파일은 언어에 관계없이 소스로 센다.
NON_SOURCE_SUFFIXES = {
    ".md", ".mdx", ".txt", ".rst", ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".xml",
    ".csv", ".tsv", ".svg", ".lock", ".log", ".map", ".snap",
}


def is_vendor(path: PurePosixPath) -> bool:
    return any(part in VENDOR_DIRS for part in path.parts[:-1])


def is_excluded(path: PurePosixPath) -> bool:
    """내용을 읽지 않고 이름만으로 빼는 파일."""
    name = path.name
    suffix = path.suffix.lower()
    if any(part in GENERATED_DIRS for part in path.parts[:-1]):
        return True
    if name in LOCK_FILES or name in SECRET_NAMES or suffix in SECRET_SUFFIXES:
        return True
    if name.startswith(".env") or name.endswith(".env"):
        return True
    return suffix in BINARY_SUFFIXES or name.endswith((".min.js", ".min.css", ".map"))


def is_source(path: PurePosixPath) -> bool:
    return path.suffix.lower() not in NON_SOURCE_SUFFIXES and not path.name.startswith(".")


def decode(data: bytes) -> str | None:
    """글자 파일이 아니면 None."""
    if b"\0" in data:
        return None
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


MASK = "[비밀값 가림]"

_KNOWN_KEYS = re.compile(
    r"AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|sk-[A-Za-z0-9_\-]{20,}"
    r"|AIza[0-9A-Za-z_\-]{30,}"
    r"|xox[abposr]-[A-Za-z0-9\-]{10,}"
    r"|(?:sk|rk)_live_[A-Za-z0-9]{16,}"
    r"|eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"
)
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
# 이름이 비밀값처럼 보이는 곳에 따옴표로 직접 적은 값
_ASSIGNED = re.compile(
    r"""(?i)((?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)[\w-]*["']?\s*[:=]\s*)"""
    r"""(["'])(?!\2)([^"'\r\n]{8,})\2"""
)
_URL_PASSWORD = re.compile(r"(\b[a-z][a-z0-9+.\-]*://[^/\s:@'\"]+:)([^@\s/'\"]+)(@)")


def mask_secrets(text: str) -> str:
    """알려진 형식만 가린다. 줄 번호가 바뀌지 않게 줄 수를 유지한다."""
    text = _PRIVATE_KEY.sub(lambda m: MASK + "\n" * m.group(0).count("\n"), text)
    text = _KNOWN_KEYS.sub(MASK, text)
    text = _ASSIGNED.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}{m.group(2)}", text)
    return _URL_PASSWORD.sub(lambda m: m.group(1) + MASK + m.group(3), text)
