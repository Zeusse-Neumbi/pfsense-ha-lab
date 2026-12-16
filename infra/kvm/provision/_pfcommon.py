"""Shared CA-bundle and private-write helpers for the provision scripts."""
import os
from pathlib import Path

CA_ENV_VARS = ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE")

def resolve_ca_verify(ca_file: Path | None, environ=None) -> str | bool:
    """--ca-file wins, else validated env bundle (file/dir), else False (unverified)."""
    if ca_file is not None:
        return str(ca_file)
    env = os.environ if environ is None else environ
    for name in CA_ENV_VARS:
        value = env.get(name)
        if not value:
            continue
        candidate = Path(value).expanduser()
        if not os.access(candidate, os.R_OK) or not (candidate.is_file() or candidate.is_dir()):
            raise ValueError(f"{name}={value!r} is not an existing readable file or directory; fix it or unset it")
        return str(candidate)
    return False

def write_private(path: Path, data: bytes) -> None:
    """Write resolved path (normalized) mode 0600 from creation; parent 0700."""
    parent = path.parent.resolve()
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(parent / path.name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if written == 0:
                raise OSError(f"short write to {path}")
            view = view[written:]
    finally:
        os.close(fd)
