"""Unit tests for recognising likely secret files and globs that would name one."""

import pytest

from askfirst.secrets import is_secret


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        "/x/.ENV.production",
        "server.pem",
        "tls.KEY",
        "cert.p12",
        "cert.pfx",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
        "id_rsa.old",
        "credentials.json",
        "credentials-prod.json",
        ".netrc",
        ".pgpass",
        ".env*",
        "*.pem",
        "secrets/*.key",
        "*.{pem,key}",
        "cred*.json",
        "credentials*.json",
    ],
)
def test_secret_paths(path: str) -> None:
    assert is_secret(path)


@pytest.mark.parametrize(
    "path",
    [
        "*",
        "*.*",
        ".*",
        ".???",
        "*.py",
        ".env.example",
        ".env.sample",
        ".env.template",
        ".env.dist",
        ".envrc",
        "id_rsa.pub",
        "env.py",
        "keys.py",
        "credentials.yaml",
        "*.json",
        "data/*/*.json",
        "*.{json,yaml}",
        "",
    ],
)
def test_other_paths_are_not_secrets(path: str) -> None:
    assert not is_secret(path)
