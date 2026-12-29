"""Provenance-only inspection of ONE official Blender Windows archive.

No extraction, execution, local installation access, or published archive/member
uploads. The canonical manifest hash describes release bytes, not runtime trust.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import PurePosixPath
import re
import stat
import struct
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

ROOT = "blender-5.2.1-windows-x64"
ARCHIVE = ROOT + ".zip"
CHECKSUM = "blender-5.2.1.sha256"
BASE = "https://download.blender.org/release/Blender5.2/"
OFFICIAL_HOSTS = {"download.blender.org", "mirror.blender.org"}
# Public release index, not observations from the user's installed tree.
EXPECTED_ARCHIVE_BYTES = 404_851_964
EXPECTED_CHECKSUM_BYTES = 777
MAX_ENTRIES = 20_000
MAX_CENTRAL_BYTES = 32 * 1024 * 1024
MAX_MEMBER_BYTES = 512 * 1024 * 1024
MAX_TREE_BYTES = 1_250_000_000
BLOCK = 1024 * 1024
MANIFEST_HEADER = (
    b"blender-install-file-inventory-v1\tsha256-default-stream-bytes"
    b"\tcase-sensitive-ordinal-relative-path\n"
)
# Expected portable-release layout. Subsequent verification must pin ALL
# individual official bytes; this coarse first-reference layout is not an
# assertion that every nested member is a trusted executable dependency.
ROOT_DIRS = {"5.2", "blender.crt", "blender.shared", "license"}
VERSION_DIRS = {"datafiles", "extensions", "python", "scripts"}
ROOT_FILE = re.compile(
    r"(?:blender[A-Za-z0-9_.-]*\.(?:exe|dll|lib|pdb|cmd)|"
    r"BlendThumb\.(?:dll|lib)|python(?:3|313)\.dll|"
    r"cycles_kernel_oneapi_aot\.dll|ucrtbase\.dll|"
    r"copyright\.txt|readme\.html|oculus\.json)\Z"
)
REQUIRED_FILES = {
    "blender.exe", "python313.dll", "5.2/python/bin/python.exe",
    "5.2/python/bin/python313.dll",
    "5.2/scripts/addons_core/io_scene_gltf2/__init__.py",
    "5.2/scripts/modules/bpy_extras/anim_utils.py",
    "blender.crt/blender.crt.manifest", "blender.shared/blender.shared.manifest",
}
RESERVED = {"CON", "PRN", "AUX", "NUL", "CLOCK$", "CONIN$", "CONOUT$"} | {
    f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in range(1, 10)
}


class ProvenanceError(ValueError):
    """Fail closed without attempting other downloads or runtime execution."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ProvenanceError(reason)


def budget(deadline: float) -> None:
    require(time.monotonic() < deadline, "provenance operation time limit")


def official_url(url: str, basename: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc in OFFICIAL_HOSTS
            and parsed.path == "/release/Blender5.2/" + basename
            and not parsed.query and not parsed.fragment,
            "unapproved official-release URL or redirect")


class OfficialRedirect(urllib.request.HTTPRedirectHandler):
    max_repeats = 1
    max_redirections = 2

    def __init__(self, basename: str):
        self.basename = basename

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        official_url(newurl, self.basename)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(basename: str, expected_bytes: int, destination, deadline: float) -> tuple[str, str]:
    """Stream only fixed public HTTPS release bytes; no fallback or retries."""
    require(basename in {ARCHIVE, CHECKSUM}, "unexpected download basename")
    url = BASE + basename
    official_url(url, basename)
    opener = urllib.request.build_opener(OfficialRedirect(basename))
    request = urllib.request.Request(url, headers={"Accept-Encoding": "identity"})
    digest = hashlib.sha256()
    count = 0
    budget(deadline)
    with opener.open(request, timeout=30) as response:
        final_url = response.geturl()
        official_url(final_url, basename)
        require(response.status == 200, "official response was not HTTP 200")
        require(response.headers.get("Content-Encoding", "identity").lower() == "identity",
                "unexpected wire encoding")
        length = response.headers.get("Content-Length")
        require(length is None or (length.isascii() and length.isdecimal()
                                    and int(length) == expected_bytes),
                "unexpected official response length")
        while True:
            budget(deadline)
            block = response.read(min(BLOCK, expected_bytes - count + 1))
            if not block:
                break
            count += len(block)
            require(count <= expected_bytes, "official response exceeds exact size")
            digest.update(block)
            destination.write(block)
    require(count == expected_bytes, "truncated official response")
    return digest.hexdigest(), final_url


def published_archive_sha(checksums: bytes) -> str:
    require(len(checksums) == EXPECTED_CHECKSUM_BYTES, "unexpected checksum document size")
    text = checksums.decode("ascii", errors="strict")
    targets = []
    seen = set()
    for line in text.splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})[ \t]+\*?([A-Za-z0-9_.-]+)", line)
        require(match is not None, "malformed official checksum row")
        digest, name = match.groups()
        require(name not in seen, "duplicate checksum basename")
        seen.add(name)
        if name == ARCHIVE:
            targets.append(digest.lower())
    require(len(targets) == 1, "missing or repeated exact archive SHA")
    return targets[0]


def central_directory(source) -> tuple[int, int]:
    """Classic one-disk ZIP only. Bound central directory before zipfile reads it."""
    source.seek(0, io.SEEK_END)
    total = source.tell()
    require(total >= 22, "truncated ZIP")
    source.seek(-22, io.SEEK_END)
    sig, disk, cd_disk, disk_count, entries, size, offset, comment = struct.unpack(
        "<4s4H2IH", source.read(22)
    )
    require(sig == b"PK\x05\x06" and comment == 0, "ZIP comment/trailing data or bad EOCD")
    require(disk == cd_disk == 0 and disk_count == entries,
            "split/multidisk ZIP is unsupported")
    require(0 < entries <= MAX_ENTRIES and 0 < size <= MAX_CENTRAL_BYTES,
            "ZIP member count or central directory size limit")
    require(offset > 0 and offset + size == total - 22,
            "ZIP64, prefix, or invalid central directory extent")
    return entries, offset


def extra_fields(extra: bytes) -> None:
    """Reject malformed extra-field layout and ZIP64 metadata."""
    position = 0
    while position < len(extra):
        require(position + 4 <= len(extra), "truncated ZIP extra-field header")
        tag, size = struct.unpack_from("<HH", extra, position)
        position += 4
        require(tag != 1 and position + size <= len(extra), "ZIP64/malformed extra field")
        position += size


def relative_member(info: zipfile.ZipInfo) -> tuple[str, bool]:
    raw = info.orig_filename
    require(raw == info.filename and len(raw) <= 1024 and raw.isascii(),
            "unsupported ZIP member name encoding/length")
    require(not any(ord(c) < 32 or ord(c) == 127 or c in '\\:<>"|?*' for c in raw),
            "unsafe ZIP member name")
    directory = raw.endswith("/")
    name = raw[:-1] if directory else raw
    segments = name.split("/")
    require(0 < len(segments) <= 32 and segments[0] == ROOT, "unexpected ZIP root/depth")
    for part in segments:
        require(part not in ("", ".", "..") and not part.endswith((".", " "))
                and part.split(".", 1)[0].upper() not in RESERVED,
                "unsafe Windows ZIP member path segment")
    kind = stat.S_IFMT(info.external_attr >> 16)
    require(kind in (0, stat.S_IFREG, stat.S_IFDIR), "symlink or special ZIP member")
    require(not (info.external_attr & (0x400 | 0x08 | 0x40)), "reparse/device ZIP member")
    require(not (kind == stat.S_IFDIR or info.external_attr & 0x10) or directory,
            "directory metadata does not match ZIP name")
    require(not directory or kind != stat.S_IFREG, "file metadata on ZIP directory")
    require(info.flag_bits & ~0x080E == 0, "encrypted/unsupported ZIP flags")
    require(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
            "unsupported ZIP compression")
    extra_fields(info.extra)
    require(0 <= info.file_size <= MAX_MEMBER_BYTES and info.compress_size >= 0,
            "ZIP member byte limit")
    require(not directory or (info.file_size == 0 and info.CRC == 0 and
                              (info.compress_size == 0 if info.compress_type == zipfile.ZIP_STORED
                               else info.compress_size <= 64)),
            "ZIP directory contains data")
    relative = "/".join(segments[1:])
    require(relative or directory, "unexpected file at archive root")
    if relative:
        parts = relative.split("/")
        if len(parts) == 1 and not directory:
            require(ROOT_FILE.fullmatch(relative) is not None, "unexpected root file")
        else:
            require(parts[0] in ROOT_DIRS, "unexpected root directory")
            if parts[0] == "5.2" and len(parts) > 1:
                require(parts[1] in VERSION_DIRS, "unexpected version resource directory")
    return relative, directory


def validate_local_header(source, info: zipfile.ZipInfo, central_offset: int) -> tuple[int, int]:
    """Check local header bounds, exact names, extra fields, and payload extent."""
    start = info.header_offset
    require(0 <= start and start + 30 <= central_offset, "invalid local ZIP header offset")
    source.seek(start)
    sig, _, flags, method, _, _, crc, compressed, length, name_len, extra_len = struct.unpack(
        "<4s5H3I2H", source.read(30)
    )
    require(sig == b"PK\x03\x04" and method == info.compress_type and flags == info.flag_bits,
            "invalid local ZIP header")
    data = start + 30 + name_len + extra_len
    require(data + info.compress_size <= central_offset and name_len <= 1024,
            "invalid local ZIP payload extent")
    require(source.read(name_len) == info.orig_filename.encode("ascii"), "local ZIP name mismatch")
    extra_fields(source.read(extra_len))
    if not flags & 8:
        require((crc, compressed, length) == (info.CRC, info.compress_size, info.file_size),
                "local ZIP size/CRC mismatch")
    end = data + info.compress_size
    if flags & 8:
        # Explicitly account for a standard (non-ZIP64) data descriptor.
        # A descriptor may have its optional four-byte signature.
        require((crc, compressed, length) in ((0, 0, 0), (info.CRC, info.compress_size, info.file_size)),
                "unexpected local descriptor size/CRC fields")
        source.seek(end)
        descriptor = source.read(min(16, central_offset - end))
        expected = struct.pack("<III", info.CRC, info.compress_size, info.file_size)
        candidates = [n for n, payload in ((12, expected), (16, b"PK\x07\x08" + expected))
                      if descriptor.startswith(payload)]
        require(len(candidates) == 1, "invalid/ambiguous ZIP data descriptor")
        end += candidates[0]
    return start, end


def inspect_archive(source, *, deadline: float) -> dict:
    """Inspect verified archive bytes and return public digest/counts only."""
    budget(deadline)
    entries, central_offset = central_directory(source)
    directories: set[str] = set()
    files = {}
    explicit = set()
    casing = {}
    offsets = []
    total = 0
    root_seen = False

    def register(path: str, is_dir: bool) -> None:
        previous = casing.setdefault(path.casefold(), path)
        require(previous == path, "case-colliding ZIP paths")
        require(path not in files if is_dir else path not in directories,
                "file/directory ZIP path collision")
        if is_dir:
            directories.add(path)

    with zipfile.ZipFile(source, "r") as archive:
        infos = archive.infolist()
        require(len(infos) == entries and archive.start_dir == central_offset,
                "central ZIP directory count/offset mismatch")
        for info in infos:
            budget(deadline)
            relative, directory = relative_member(info)
            offsets.append(validate_local_header(source, info, central_offset))
            if directory:
                with archive.open(info, "r") as member:
                    require(member.read(1) == b"", "ZIP directory expands to data")
            if not relative:
                require(not root_seen, "duplicate ZIP root directory")
                root_seen = True
                continue
            require(relative not in explicit, "duplicate ZIP member")
            explicit.add(relative)
            for parent in PurePosixPath(relative).parents:
                if str(parent) != ".":
                    register(str(parent), True)
            register(relative, directory)
            if not directory:
                files[relative] = (info, None)
                total += info.file_size
                require(total <= MAX_TREE_BYTES, "archive expanded byte limit")
        offsets.sort()
        require(offsets[0][0] == 0 and offsets[-1][1] == central_offset and all(a[1] == b[0] for a, b in zip(offsets, offsets[1:])),
                "prefixed, overlapping, or unaccounted ZIP local data")
        require(ROOT_DIRS <= directories and {"5.2/" + x for x in VERSION_DIRS} <= directories
                and REQUIRED_FILES <= files.keys(),
                "official portable release layout incomplete")
        require(any(path.startswith("5.2/scripts/startup/") for path in files),
                "missing bundled startup resources")
        for relative, (info, _) in files.items():
            budget(deadline)
            digest = hashlib.sha256()
            count = 0
            with archive.open(info, "r") as member:
                while True:
                    budget(deadline)
                    block = member.read(min(BLOCK, info.file_size - count + 1))
                    if not block:
                        break
                    count += len(block)
                    require(count <= info.file_size, "ZIP member exceeded declared size")
                    digest.update(block)
            require(count == info.file_size, "ZIP member truncated")
            files[relative] = (info, digest.hexdigest())
    # Match the previously specified canonical manifest protocol exactly; ASCII
    # relative paths make ordinal sorting platform-independent. Infer all parent
    # dirs and retain every explicit empty dir. The text itself is not published.
    manifest = hashlib.sha256(MANIFEST_HEADER)
    manifest_bytes = len(MANIFEST_HEADER)
    for path in sorted(directories):
        row = f"D\t{path}\n".encode("ascii")
        manifest.update(row)
        manifest_bytes += len(row)
    for path in sorted(files):
        info, digest = files[path]
        row = f"F\t{info.file_size}\t{digest}\t{path}\n".encode("ascii")
        manifest.update(row)
        manifest_bytes += len(row)
    cache = [info.file_size for path, (info, _) in files.items() if path.lower().endswith(".pyc")]
    exe_info, exe_sha = files["blender.exe"]
    return {"archive_members": entries, "directories": len(directories), "files": len(files),
            "uncompressed_file_bytes": total, "canonical_manifest_bytes": manifest_bytes,
            "canonical_manifest_sha256": manifest.hexdigest(), "manifest_protocol": "blender-install-file-inventory-v1",
            "official_pyc_files": len(cache), "official_pyc_bytes": sum(cache),
            "blender_exe_bytes": exe_info.file_size, "blender_exe_sha256": exe_sha}


def main() -> None:
    # No path/url/size inputs: this is one first-party public release only.
    deadline = time.monotonic() + 9 * 60
    checksums = io.BytesIO()
    checksum_sha, checksum_url = download(CHECKSUM, EXPECTED_CHECKSUM_BYTES, checksums, deadline)
    published = published_archive_sha(checksums.getvalue())
    # A seekable temporary file holds only the downloaded container. Never
    # extract, persist, execute, or upload the actual archive/member contents.
    with tempfile.TemporaryFile(mode="w+b") as source:
        actual, archive_url = download(ARCHIVE, EXPECTED_ARCHIVE_BYTES, source, deadline)
        require(actual == published, "official archive SHA-256 mismatch")
        report = inspect_archive(source, deadline=deadline)
    report.update({"scope": "official release provenance only; no runtime qualification",
                   "release": "Blender 5.2.1 Windows x64 portable", "checksum_url": checksum_url,
                   "archive_url": archive_url, "checksum_document_sha256": checksum_sha,
                   "published_archive_sha256": published, "verified_archive_sha256": actual,
                   "compressed_archive_bytes": EXPECTED_ARCHIVE_BYTES})
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except ProvenanceError as exc:
        raise SystemExit(f"Official provenance refused: {exc}") from None
    except (OSError, ValueError, RuntimeError, struct.error, zipfile.BadZipFile) as exc:
        # No generic fallback, no partial success output, and no raw external
        # member names or response data in logs.
        raise SystemExit(f"Official provenance failed: {type(exc).__name__}") from None
