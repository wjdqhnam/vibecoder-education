from pathlib import PurePosixPath

import pytest

from apps.analysis.domain import files
from apps.analysis.domain.errors import InvalidSource
from apps.analysis.domain.job import parse_repository_url


@pytest.mark.parametrize(
    "path",
    [".env", "app/.env.local", "prod.env", "certs/server.pem", "id_rsa", "package-lock.json",
     "logo.png", "static/app.min.js", ".next/server.js", ".aws/credentials"],
)
def test_excluded_files(path):
    assert files.is_excluded(PurePosixPath(path))


@pytest.mark.parametrize("path", ["main.py", "src/App.tsx", "cmd/server.go", "Makefile", "lib/x.zig", "README.md"])
def test_kept_files(path):
    assert not files.is_excluded(PurePosixPath(path))


@pytest.mark.parametrize(
    "secret",
    [
        'const key = "AKIAABCDEFGHIJKLMNOP";',
        "token: ghp_abcdefghijklmnopqrstuvwxyz012345",
        "ANTHROPIC = sk-ant-api03-abcdefghijklmnopqrstuvwxyz",
        'DB_PASSWORD = "hunter2hunter2"',
        '{"client_secret": "abcd1234efgh5678"}',
        "postgres://admin:s3cretpass@db.example.com/app",
    ],
)
def test_secrets_are_masked(secret):
    masked = files.mask_secrets(secret)
    assert files.MASK in masked
    for value in ("AKIAABCDEFGHIJKLMNOP", "ghp_abc", "sk-ant-api03", "hunter2", "abcd1234efgh", "s3cretpass"):
        assert value not in masked


def test_private_key_masking_keeps_line_numbers():
    text = "a\n-----BEGIN RSA PRIVATE KEY-----\nAAAA\nBBBB\n-----END RSA PRIVATE KEY-----\nz\n"
    masked = files.mask_secrets(text)
    assert "AAAA" not in masked
    assert masked.count("\n") == text.count("\n")
    assert masked.splitlines()[-1] == "z"


@pytest.mark.parametrize(
    "code",
    ["const token = getToken(request)", 'password = os.environ["DB_PASSWORD"]', "if (!apiKey) return;"],
)
def test_ordinary_code_is_not_masked(code):
    assert files.mask_secrets(code) == code


@pytest.mark.parametrize("url", ["https://github.com/owner/repo", "https://github.com/owner/repo.git/"])
def test_repository_url(url):
    repository = parse_repository_url(url)
    assert (repository.owner, repository.name) == ("owner", "repo")


@pytest.mark.parametrize(
    "url",
    ["github.com/owner/repo", "https://github.com/owner", "https://github.com/owner/..",
     "https://evil.com/github.com/owner/repo", "https://github.com/owner/repo/tree/main"],
)
def test_bad_repository_url(url):
    with pytest.raises(InvalidSource):
        parse_repository_url(url)
