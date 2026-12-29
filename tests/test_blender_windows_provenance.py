"""Offline adversarial tests: synthetic ZIPs only, no download or runtime use."""
import hashlib
import io
import stat
import struct
import time
import unittest
import warnings
import zipfile
from unittest.mock import patch

from scripts import inspect_blender_windows_provenance as p


BASE_FILES = {name: ("synthetic:" + name).encode("ascii") for name in p.REQUIRED_FILES}
BASE_FILES["5.2/scripts/startup/example.py"] = b"not executed"
BASE_FILES["license/fixture.txt"] = b"test license"
BASE_FILES["5.2/datafiles/fixture.txt"] = b"data"
BASE_FILES["5.2/extensions/system/fixture.txt"] = b"extension metadata"
ROOT = p.ROOT + "/"


def make_archive(extra=(), *, files=None, root=True, compression=zipfile.ZIP_DEFLATED,
                 unseekable=False) -> bytes:
    class NonSeekable(io.BytesIO):
        def seek(self, *args):
            raise OSError("stream does not seek")

    stream = NonSeekable() if unseekable else io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # intentional duplicate fixture
        with zipfile.ZipFile(stream, "w", compression=compression) as z:
            if root:
                z.writestr(ROOT, b"")
            for name, content in (BASE_FILES if files is None else files).items():
                z.writestr(ROOT + name, content)
            for item, content in extra:
                z.writestr(item, content)
    return stream.getvalue()


def inspect(raw: bytes):
    return p.inspect_archive(io.BytesIO(raw), deadline=time.monotonic() + 10)


class ChecksumAndURLTests(unittest.TestCase):
    def test_exact_checksum_selection(self):
        digest = "a" * 64
        checksum = (f"{'b' * 64}  another.zip\n{digest}  {p.ARCHIVE}\n").encode()
        with patch.object(p, "EXPECTED_CHECKSUM_BYTES", len(checksum)):
            self.assertEqual(p.published_archive_sha(checksum), digest)

    def test_reject_missing_duplicate_malformed_and_wrong_size_checksum(self):
        good = f"{'a' * 64}  {p.ARCHIVE}\n".encode()
        bad = [b"not a hash\n", good + good, f"{'a' * 64}  not.zip\n".encode(),
               f"{'a' * 64}  ../{p.ARCHIVE}\n".encode()]
        for content in bad:
            with self.subTest(content=content), patch.object(p, "EXPECTED_CHECKSUM_BYTES", len(content)):
                with self.assertRaises(p.ProvenanceError):
                    p.published_archive_sha(content)
        with self.assertRaises(p.ProvenanceError):
            p.published_archive_sha(good)

    def test_official_url_only(self):
        p.official_url(p.BASE + p.ARCHIVE, p.ARCHIVE)
        p.official_url("https://mirror.blender.org/release/Blender5.2/" + p.ARCHIVE, p.ARCHIVE)
        for url in ("http://download.blender.org/release/Blender5.2/" + p.ARCHIVE,
                    "https://download.blender.org.evil.test/release/Blender5.2/" + p.ARCHIVE,
                    "https://user@download.blender.org/release/Blender5.2/" + p.ARCHIVE,
                    p.BASE + p.ARCHIVE + "?other=1", p.BASE + "../" + p.ARCHIVE,
                    p.BASE + p.CHECKSUM):
            with self.subTest(url=url), self.assertRaises(p.ProvenanceError):
                p.official_url(url, p.ARCHIVE)

    def test_redirect_rejected_before_connection(self):
        handler = p.OfficialRedirect(p.ARCHIVE)
        with self.assertRaises(p.ProvenanceError):
            handler.redirect_request(None, None, 302, None, {}, "https://evil.test/" + p.ARCHIVE)

    def test_bounded_download_without_network(self):
        class FakeResponse(io.BytesIO):
            status = 200

            def geturl(self):
                return p.BASE + p.CHECKSUM

        class FakeOpener:
            def __init__(self, body, headers):
                self.body = body
                self.headers = headers

            def open(self, request, timeout):
                response = FakeResponse(self.body)
                response.headers = self.headers
                return response

        for body, headers, allowed in [(b"123", {"Content-Length": "3"}, True),
                                       (b"1234", {}, False), (b"12", {}, False),
                                       (b"123", {"Content-Length": "4"}, False),
                                       (b"123", {"Content-Encoding": "gzip"}, False)]:
            with self.subTest(body=body, headers=headers), patch.object(
                    p.urllib.request, "build_opener", return_value=FakeOpener(body, headers)):
                destination = io.BytesIO()
                if allowed:
                    result = p.download(p.CHECKSUM, 3, destination, time.monotonic() + 5)
                    self.assertEqual(result[0], hashlib.sha256(body).hexdigest())
                    self.assertEqual(destination.getvalue(), body)
                else:
                    with self.assertRaises(p.ProvenanceError):
                        p.download(p.CHECKSUM, 3, destination, time.monotonic() + 5)


class OrchestrationTests(unittest.TestCase):
    def test_mismatched_download_hash_stops_before_zip_parser(self):
        body = f"{'a' * 64}  {p.ARCHIVE}\n".encode()

        def fake_download(name, size, destination, deadline):
            if name == p.CHECKSUM:
                destination.write(body)
                return hashlib.sha256(body).hexdigest(), p.BASE + name
            destination.write(b"bad archive")
            return "b" * 64, p.BASE + name

        with patch.object(p, "EXPECTED_CHECKSUM_BYTES", len(body)), patch.object(
                p, "download", side_effect=fake_download) as download, patch.object(
                p, "inspect_archive") as parser, patch("builtins.print") as output:
            with self.assertRaisesRegex(p.ProvenanceError, "SHA-256 mismatch"):
                p.main()
            self.assertEqual(download.call_count, 2)
            parser.assert_not_called()
            output.assert_not_called()

    def test_valid_mock_download_returns_only_provenance(self):
        raw = make_archive()
        digest = hashlib.sha256(raw).hexdigest()
        body = f"{digest}  {p.ARCHIVE}\n".encode()

        def fake_download(name, size, destination, deadline):
            data = body if name == p.CHECKSUM else raw
            destination.write(data)
            return hashlib.sha256(data).hexdigest(), p.BASE + name

        with patch.object(p, "EXPECTED_CHECKSUM_BYTES", len(body)), patch.object(
                p, "EXPECTED_ARCHIVE_BYTES", len(raw)), patch.object(p, "download", side_effect=fake_download), patch(
                "builtins.print") as output:
            p.main()
            output.assert_called_once()
            summary = output.call_args.args[0]
            self.assertIn(digest, summary)
            self.assertIn("canonical_manifest_sha256", summary)
            self.assertNotIn("synthetic:", summary)
            self.assertNotIn("5.2/scripts/startup/example.py", summary)
            self.assertIn("no runtime qualification", summary)


class ArchiveGuardTests(unittest.TestCase):
    def test_canonical_digest_matches_independent_expected_rows(self):
        files = dict(BASE_FILES, **{"5.2/python/lib/test.pyc": b"cache"})
        result = inspect(make_archive([(ROOT + "5.2/datafiles/", b"")], files=files))
        dirs = {"5.2/datafiles"}
        for path in files:
            parts = path.split("/")
            dirs |= {"/".join(parts[:i]) for i in range(1, len(parts))}
        expected = b"blender-install-file-inventory-v1\tsha256-default-stream-bytes\tcase-sensitive-ordinal-relative-path\n"
        expected += "".join(f"D\t{x}\n" for x in sorted(dirs)).encode()
        expected += "".join(f"F\t{len(files[x])}\t{hashlib.sha256(files[x]).hexdigest()}\t{x}\n"
                            for x in sorted(files)).encode()
        self.assertEqual(result["canonical_manifest_sha256"], hashlib.sha256(expected).hexdigest())
        self.assertEqual(result["canonical_manifest_bytes"], len(expected))
        self.assertEqual(result["directories"], len(dirs))
        self.assertEqual(result["files"], len(files))
        self.assertEqual(result["official_pyc_files"], 1)
        self.assertEqual(result["official_pyc_bytes"], 5)
        self.assertEqual(result["blender_exe_sha256"], hashlib.sha256(files["blender.exe"]).hexdigest())

    def test_stored_deflated_and_descriptor_variants_have_identical_manifest(self):
        first = inspect(make_archive(compression=zipfile.ZIP_STORED))
        for raw in (make_archive(root=False), make_archive(unseekable=True)):
            other = inspect(raw)
            self.assertEqual(other["canonical_manifest_sha256"], first["canonical_manifest_sha256"])

    def test_reject_path_escape_windows_names_and_wrong_root(self):
        for name in ("/" + ROOT + "escape", ROOT + "../escape", ROOT + "5.2//python/x",
                     ROOT + "5.2/python/../../x", ROOT + "5.2/python/CON.txt", ROOT + "5.2/python/CLOCK$",
                     ROOT + "5.2/python/x.", ROOT + "5.2/python/x ", ROOT + "5.2/python/x:y",
                     ROOT + "5.2/python/\u00e9", "another-root/blender.exe",
                     ROOT + "unexpected.bin", ROOT + "5.2/extra/x.py"):
            with self.subTest(name=name), self.assertRaises(p.ProvenanceError):
                inspect(make_archive([(name, b"x")]))

    def test_raw_backslash_and_nul_names_rejected_cross_platform(self):
        name = (ROOT + "5.2/python/x/y").encode("ascii")
        raw = make_archive([(name.decode("ascii"), b"x")])
        self.assertEqual(raw.count(name), 2)
        # Modify both raw local and central names without rebuilding the archive;
        # zipfile's writer normalizes a backslash on Windows before serialization.
        for bad in (name[:-2] + b"\\y", name[:-2] + b"\x00y"):
            self.assertEqual(len(name), len(bad))
            with self.subTest(bad=bad), self.assertRaises(p.ProvenanceError):
                inspect(raw.replace(name, bad))

    def test_duplicate_case_and_file_directory_collisions(self):
        for extra in ([(ROOT + "blender.exe", b"again")], [(ROOT + "Blender.exe", b"case")],
                      [(ROOT + "5.2/python/X", b"1"), (ROOT + "5.2/python/x/y", b"2")],
                      [(ROOT + "5.2/python/x/y", b"1"), (ROOT + "5.2/python/x", b"2")],
                      [(ROOT + "5.2/python/x/", b""), (ROOT + "5.2/python/x/", b"")],
                      [(ROOT, b"")]):
            with self.subTest(extra=extra), self.assertRaises(p.ProvenanceError):
                inspect(make_archive(extra))

    def test_special_file_and_reparse_rejected(self):
        for attributes in ((stat.S_IFLNK | 0o777) << 16, (stat.S_IFIFO | 0o644) << 16, 0x400):
            member = zipfile.ZipInfo(ROOT + "5.2/python/x")
            member.external_attr = attributes
            with self.subTest(attributes=attributes), self.assertRaises(p.ProvenanceError):
                inspect(make_archive([(member, b"x")]))

    def test_directory_data_rejected(self):
        with self.assertRaises(p.ProvenanceError):
            inspect(make_archive([(ROOT + "5.2/python/x/", b"not empty")]))

    def test_missing_required_layout_rejected(self):
        small = dict(BASE_FILES)
        small.pop("blender.exe")
        with self.assertRaises(p.ProvenanceError):
            inspect(make_archive(files=small))

    def test_unsupported_compression_rejected(self):
        info = zipfile.ZipInfo(ROOT + "5.2/python/x")
        info.compress_type = zipfile.ZIP_BZIP2
        with self.assertRaises(p.ProvenanceError):
            inspect(make_archive([(info, b"x")]))

    def test_zip64_and_extra_field_rejected(self):
        info = zipfile.ZipInfo(ROOT + "5.2/python/x")
        info.extra = struct.pack("<HH", 1, 0)
        with self.assertRaises(p.ProvenanceError):
            inspect(make_archive([(info, b"x")]))
        with self.assertRaises(p.ProvenanceError):
            p.extra_fields(b"\x01")

    def test_member_central_total_and_entry_limits_fail(self):
        raw = make_archive()
        for name, limit in [("MAX_MEMBER_BYTES", 1), ("MAX_TREE_BYTES", 1),
                            ("MAX_CENTRAL_BYTES", 1), ("MAX_ENTRIES", 1)]:
            with self.subTest(limit=name), patch.object(p, name, limit), self.assertRaises(p.ProvenanceError):
                inspect(raw)

    def test_trailing_prefix_and_multidisk_rejected(self):
        raw = make_archive()
        multidisk = bytearray(raw)
        struct.pack_into("<H", multidisk, len(raw) - 18, 1)
        for value in (raw + b"trailer", b"prefix" + raw, bytes(multidisk), raw[:-8]):
            with self.subTest(length=len(value)), self.assertRaises(p.ProvenanceError):
                inspect(value)

    def test_local_name_mismatch_and_encryption_rejected(self):
        raw = bytearray(make_archive(root=False))
        raw[30] = ord("X")
        with self.assertRaises(p.ProvenanceError):
            inspect(bytes(raw))
        raw = bytearray(make_archive(root=False))
        cd = raw.index(b"PK\x01\x02")
        # Set encrypted bit in both local and central flags.
        struct.pack_into("<H", raw, 6, struct.unpack_from("<H", raw, 6)[0] | 1)
        struct.pack_into("<H", raw, cd + 8, struct.unpack_from("<H", raw, cd + 8)[0] | 1)
        with self.assertRaises(p.ProvenanceError):
            inspect(bytes(raw))

    def test_crc_failure_rejected(self):
        raw = bytearray(make_archive(root=False, compression=zipfile.ZIP_STORED))
        name_len, extra_len = struct.unpack_from("<HH", raw, 26)
        raw[30 + name_len + extra_len] ^= 1
        with self.assertRaises(zipfile.BadZipFile):
            inspect(bytes(raw))

    def test_expired_budget_rejected(self):
        with self.assertRaises(p.ProvenanceError):
            p.inspect_archive(io.BytesIO(make_archive()), deadline=time.monotonic() - 1)


if __name__ == "__main__":
    unittest.main()
