"""Unit tests for the offline repository checks (stdlib unittest only).

Run: python3 -m unittest discover -s tools/tests -v
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parents[1]


def _load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


check_evidence = _load_tool("check_evidence")
check_evidence_policy = _load_tool("check_evidence_policy")
check_hygiene = _load_tool("check_hygiene")
check_pr_metadata = _load_tool("check_pr_metadata")
check_i18n = _load_tool("check_i18n")
check_repo = _load_tool("check_repo")

HEX64 = "a" * 64
VALID_RUN_ID = "20261212T120000Z-e03-r01"
PING_LOG_BYTES = b"log\n"
PING_LOG_SHA256 = hashlib.sha256(PING_LOG_BYTES).hexdigest()


def valid_metadata(**overrides):
    data = {
        "run_id": VALID_RUN_ID,
        "experiment_id": "E03",
        "hypothesis": "H1",
        "started_utc": "2026-12-12T12:00:00Z",
        "operator": "tester",
        "git_commit": "0123abc",
        "snapshot": "ha-working",
        "pfsense_version": "2.7.2",
        "config_sha256": {"fw1": HEX64, "fw2": "b" * 64},
        "notes": "",
        "artifacts": [
            {"path": "ping.log", "sha256": PING_LOG_SHA256, "bytes": len(PING_LOG_BYTES)}
        ],
    }
    data.update(overrides)
    return data


def write_run(root: Path, run_id: str, metadata: dict) -> Path:
    run_dir = root / "results" / "raw" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    return run_dir


class TestCheckEvidence(unittest.TestCase):
    def test_valid_metadata_passes(self):
        self.assertEqual(
            check_evidence.validate_metadata(
                valid_metadata(), run_dir_name=VALID_RUN_ID
            ),
            [],
        )

    def test_additional_properties_allowed(self):
        data = valid_metadata(future_field="anything")
        self.assertEqual(check_evidence.validate_metadata(data), [])

    def test_missing_required_field_fails(self):
        data = valid_metadata()
        del data["hypothesis"]
        errors = check_evidence.validate_metadata(data)
        self.assertTrue(any("hypothesis" in e for e in errors), errors)

    def test_bad_run_id_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(run_id="not-a-run-id")
        )
        self.assertTrue(any("run_id" in e for e in errors), errors)

    def test_experiment_mismatch_with_run_id_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(experiment_id="E01"), run_dir_name=VALID_RUN_ID
        )
        self.assertTrue(any("does not match" in e for e in errors), errors)

    def test_unknown_experiment_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(experiment_id="E09")
        )
        self.assertTrue(any("experiment_id" in e for e in errors), errors)

    def test_bad_config_hash_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(config_sha256={"fw1": "xyz", "fw2": HEX64})
        )
        self.assertTrue(any("config_sha256.fw1" in e for e in errors), errors)

    def test_missing_fw2_hash_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(config_sha256={"fw1": HEX64})
        )
        self.assertTrue(any("fw2" in e for e in errors), errors)

    def test_bad_artifact_hash_and_bytes_fail(self):
        data = valid_metadata(
            artifacts=[{"path": "x.pcap", "sha256": "nope", "bytes": -1}]
        )
        errors = check_evidence.validate_metadata(data)
        self.assertTrue(any("artifacts[0].sha256" in e for e in errors), errors)
        self.assertTrue(any("artifacts[0].bytes" in e for e in errors), errors)

    def test_bad_started_utc_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(started_utc="yesterday-ish")
        )
        self.assertTrue(any("started_utc" in e for e in errors), errors)

    def test_dir_name_must_equal_run_id(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(), run_dir_name="20261212T120000Z-e03-r02"
        )
        self.assertTrue(any("does not equal" in e for e in errors), errors)

    def test_fabricated_run_id_timestamp_fails(self):
        # Month 13 / day 40 match the regex shape but are not real dates.
        errors = check_evidence.validate_metadata(
            valid_metadata(run_id="20261340T120000Z-e03-r01")
        )
        self.assertTrue(any("run_id" in e and "calendar" in e for e in errors), errors)
        errors = check_evidence.validate_metadata(
            valid_metadata(run_id="20260230T120000Z-e03-r01")
        )
        self.assertTrue(any("calendar" in e for e in errors), errors)

    def test_started_utc_mismatch_with_run_id_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(started_utc="2026-12-12T13:00:00Z")
        )
        self.assertTrue(any("started_utc" in e and "run_id" in e for e in errors), errors)

    def test_started_utc_offset_normalizes_to_run_id(self):
        data = valid_metadata(started_utc="2026-12-12T14:00:00+02:00")
        self.assertEqual(check_evidence.validate_metadata(data), [])

    def test_started_utc_invalid_offset_minutes_fail(self):
        # Offset minutes above 59 are not RFC 3339, even if fromisoformat
        # would normalize them onto the run-id timestamp.
        for bad in ("2026-12-12T12:00:00+00:60", "2026-12-12T12:00:00+01:99"):
            errors = check_evidence.validate_metadata(valid_metadata(started_utc=bad))
            self.assertTrue(any("started_utc" in e for e in errors), (bad, errors))

    def test_started_utc_year_boundary_overflow_is_field_error(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(started_utc="0001-01-01T00:00:00+01:00")
        )
        self.assertTrue(any("started_utc" in e for e in errors), errors)

    def test_started_utc_space_separator_and_invalid_date_fail(self):
        for bad in ("2026-12-12 12:00:00Z", "2026-13-12T12:00:00Z",
                    "2026-12-12T25:00:00Z", " 2026-12-12T12:00:00Z",
                    "2026-12-12T12:00:00"):
            errors = check_evidence.validate_metadata(valid_metadata(started_utc=bad))
            self.assertTrue(any("started_utc" in e for e in errors), (bad, errors))

    def test_empty_operator_git_snapshot_pfsense_fail(self):
        for field in ("operator", "git_commit", "snapshot", "pfsense_version"):
            errors = check_evidence.validate_metadata(valid_metadata(**{field: "  "}))
            self.assertTrue(any(field in e for e in errors), (field, errors))

    def test_git_commit_pattern(self):
        for bad in ("abc", "xyz1234", "g" * 7, "a" * 41, "0123abc\n"):
            errors = check_evidence.validate_metadata(valid_metadata(git_commit=bad))
            self.assertTrue(any("git_commit" in e for e in errors), (bad, errors))
        self.assertEqual(
            check_evidence.validate_metadata(valid_metadata(git_commit="a" * 40)), []
        )

    def test_empty_artifacts_fails(self):
        errors = check_evidence.validate_metadata(valid_metadata(artifacts=[]))
        self.assertTrue(any("artifacts" in e for e in errors), errors)

    def test_duplicate_artifact_paths_fail(self):
        artifact = {"path": "ping.log", "sha256": "c" * 64}
        errors = check_evidence.validate_metadata(
            valid_metadata(artifacts=[artifact, dict(artifact)])
        )
        self.assertTrue(any("duplicate" in e for e in errors), errors)

    def test_absolute_and_traversal_artifact_paths_fail(self):
        for bad_path in ("/etc/passwd", "../evil.log", "a/../../evil.log",
                         "..\\evil.log", "sub/../..//evil.log"):
            errors = check_evidence.validate_metadata(
                valid_metadata(artifacts=[{"path": bad_path, "sha256": "c" * 64}])
            )
            self.assertTrue(any("artifacts[0].path" in e for e in errors), (bad_path, errors))

    def test_artifact_hash_mismatch_on_disk_fails_and_match_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = write_run(root, VALID_RUN_ID, valid_metadata())
            # Absent non-capture artifact: only captures may be absent.
            errors, _ = check_evidence.check_root(root)
            self.assertTrue(any("file missing" in e for e in errors), errors)
            # Present but tampered: declared hash no longer matches.
            (run_dir / "ping.log").write_bytes(b"tampered\n")
            errors, _ = check_evidence.check_root(root)
            self.assertTrue(any("sha256" in e for e in errors), errors)
            self.assertTrue(any("bytes" in e for e in errors), errors)
            # Present and matching: passes.
            (run_dir / "ping.log").write_bytes(PING_LOG_BYTES)
            errors, _ = check_evidence.check_root(root)
            self.assertEqual(errors, [])

    def test_absent_capture_passes_format_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = valid_metadata(
                artifacts=[{"path": "capture.PCAPNG", "sha256": "c" * 64}]
            )
            write_run(root, VALID_RUN_ID, capture)
            errors, _ = check_evidence.check_root(root)
            self.assertEqual(errors, [])

    def test_require_present_rejects_absent_capture(self):
        # CI/checkout mode allows an absent gitignored capture, but the
        # collector's require-present publication mode must not: there
        # the operator supplied the bytes, so a vanished capture fails.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture_bytes = b"pcap-bytes\n"
            capture = valid_metadata(
                artifacts=[
                    {
                        "path": "capture.pcap",
                        "sha256": hashlib.sha256(capture_bytes).hexdigest(),
                        "bytes": len(capture_bytes),
                    }
                ]
            )
            run_dir = write_run(root, VALID_RUN_ID, capture)
            # Default (CI) mode: absent capture passes format-only.
            errors, _ = check_evidence.check_root(root)
            self.assertEqual(errors, [])
            # Require-present mode: the same absent capture fails.
            errors, _ = check_evidence.check_root(
                root, require_present_artifacts=True
            )
            self.assertTrue(any("file missing" in e for e in errors), errors)
            errors = check_evidence.validate_metadata(
                capture,
                run_dir_name=VALID_RUN_ID,
                run_dir=run_dir,
                require_present_artifacts=True,
            )
            self.assertTrue(any("file missing" in e for e in errors), errors)
            # Present with matching hash/bytes passes require-present.
            (run_dir / "capture.pcap").write_bytes(capture_bytes)
            errors, _ = check_evidence.check_root(
                root, require_present_artifacts=True
            )
            self.assertEqual(errors, [])
            # CLI flag mirrors the API; default CLI keeps CI behaviour.
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(check_evidence.main([str(root)]), 0)
            (run_dir / "capture.pcap").unlink()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    check_evidence.main(
                        ["--require-present-artifacts", str(root)]
                    ),
                    1,
                )
                self.assertEqual(check_evidence.main([str(root)]), 0)

    def test_unreadable_artifact_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = write_run(root, VALID_RUN_ID, valid_metadata())
            (run_dir / "ping.log").write_bytes(PING_LOG_BYTES)
            with mock.patch.object(
                check_evidence,
                "_sha256_and_size_of_file",
                side_effect=OSError("denied"),
            ):
                errors = check_evidence.validate_metadata(
                    valid_metadata(), run_dir_name=VALID_RUN_ID, run_dir=run_dir
                )
            self.assertTrue(any("cannot be read" in e for e in errors), errors)

    def test_symlink_artifact_escaping_run_rejected_without_disclosure(self):
        # A declared artifact that is a symlink to a file outside the run
        # must be rejected before anything is opened, even when the
        # target's bytes match the declared hash — and the error must not
        # disclose the target's computed digest or size.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside-secret.log"
            outside_bytes = b"x" * 424242
            outside.write_bytes(outside_bytes)
            outside_sha = hashlib.sha256(outside_bytes).hexdigest()
            for declared_sha, declared_bytes in (
                (outside_sha, len(outside_bytes)),  # bytes would validate
                ("c" * 64, len(PING_LOG_BYTES)),  # mismatch would print actual
            ):
                with self.subTest(matching=declared_sha == outside_sha):
                    metadata = valid_metadata(
                        artifacts=[
                            {
                                "path": "ping.log",
                                "sha256": declared_sha,
                                "bytes": declared_bytes,
                            }
                        ]
                    )
                    run_dir = write_run(root, VALID_RUN_ID, metadata)
                    link = run_dir / "ping.log"
                    if link.is_symlink() or link.exists():
                        link.unlink()
                    try:
                        link.symlink_to(outside)
                    except OSError as exc:  # pragma: no cover - platform w/o symlink
                        self.skipTest(f"symlinks unavailable: {exc}")
                    errors, _ = check_evidence.check_root(root)
                    joined = "\n".join(errors)
                    self.assertTrue(
                        any("symlink" in e for e in errors), errors
                    )
                    self.assertNotIn(outside_sha, joined)
                    self.assertNotIn(str(len(outside_bytes)), joined)
                    # Require-present mode rejects it too (not "missing",
                    # and never by hashing the outside target).
                    errors = check_evidence.validate_metadata(
                        metadata,
                        run_dir_name=VALID_RUN_ID,
                        run_dir=run_dir,
                        require_present_artifacts=True,
                    )
                    self.assertTrue(
                        any("symlink" in e for e in errors), errors
                    )
                    link.unlink()

    def test_symlink_directory_traversal_rejected_without_disclosure(self):
        # artifact path descends through a symlinked directory inside the
        # run but resolves to a file outside it: rejected by containment,
        # again without disclosing the outside file's digest/size.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside_dir = root / "outside-dir"
            outside_dir.mkdir()
            outside_file = outside_dir / "evil.log"
            outside_bytes = b"y" * 31337
            outside_file.write_bytes(outside_bytes)
            outside_sha = hashlib.sha256(outside_bytes).hexdigest()
            metadata = valid_metadata(
                artifacts=[
                    {
                        "path": "linkdir/evil.log",
                        "sha256": outside_sha,
                        "bytes": len(outside_bytes),
                    }
                ]
            )
            run_dir = write_run(root, VALID_RUN_ID, metadata)
            try:
                (run_dir / "linkdir").symlink_to(
                    outside_dir, target_is_directory=True
                )
            except OSError as exc:  # pragma: no cover - platform w/o symlink
                self.skipTest(f"symlinks unavailable: {exc}")
            errors, _ = check_evidence.check_root(root)
            joined = "\n".join(errors)
            self.assertTrue(any("escapes" in e for e in errors), errors)
            self.assertNotIn(outside_sha, joined)
            self.assertNotIn(str(len(outside_bytes)), joined)

    def test_internal_symlink_artifact_rejected_and_regular_file_passes(self):
        # Even a symlink whose target stays inside the run is rejected:
        # artifacts on disk must be regular files. Replacing it with a
        # regular file carrying the declared bytes passes again.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = write_run(root, VALID_RUN_ID, valid_metadata())
            (run_dir / "real.log").write_bytes(PING_LOG_BYTES)
            try:
                (run_dir / "ping.log").symlink_to(run_dir / "real.log")
            except OSError as exc:  # pragma: no cover - platform w/o symlink
                self.skipTest(f"symlinks unavailable: {exc}")
            errors, _ = check_evidence.check_root(root)
            self.assertTrue(any("symlink" in e for e in errors), errors)
            (run_dir / "ping.log").unlink()
            (run_dir / "ping.log").write_bytes(PING_LOG_BYTES)
            errors, _ = check_evidence.check_root(root)
            self.assertEqual(errors, [])

    def test_symlinked_metadata_json_rejected_without_reading_target(self):
        # metadata.json symlink -> file outside the run (even with fully
        # valid contents) is rejected before reading; a symlink to a
        # regular file inside the run is rejected too. The errors must
        # not disclose the target's contents or path. Restoring a
        # regular metadata.json passes again.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata = valid_metadata(operator="LEAKMARKER-outside")
            run_dir = write_run(root, VALID_RUN_ID, metadata)
            (run_dir / "ping.log").write_bytes(PING_LOG_BYTES)
            outside = root / "outside-metadata-LEAKMARKER.json"
            outside.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
            inside_target = run_dir / "real-metadata.json"
            inside_target.write_text(
                json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
            )
            meta_path = run_dir / "metadata.json"
            for target in (outside, inside_target):
                with self.subTest(target_is_outside=target == outside):
                    meta_path.unlink()
                    try:
                        meta_path.symlink_to(target)
                    except OSError as exc:  # pragma: no cover - no symlink support
                        self.skipTest(f"symlinks unavailable: {exc}")
                    errors, _ = check_evidence.check_root(root)
                    joined = "\n".join(errors)
                    self.assertTrue(
                        any("metadata.json is a symlink" in e for e in errors),
                        errors,
                    )
                    self.assertNotIn("LEAKMARKER", joined)
                    self.assertNotIn(outside.name, joined)
                    # Direct API agrees with the checkout scan.
                    errors = check_evidence.validate_metadata_file(meta_path)
                    self.assertTrue(
                        any("metadata.json is a symlink" in e for e in errors),
                        errors,
                    )
            # Regular metadata.json file: passes again.
            meta_path.unlink()
            meta_path.write_text(
                json.dumps(valid_metadata(), indent=2) + "\n", encoding="utf-8"
            )
            errors, _ = check_evidence.check_root(root)
            self.assertEqual(errors, [])

    def test_metadata_via_symlinked_directory_rejected(self):
        # metadata.json reached through a symlinked directory inside the
        # run but resolving outside it: rejected by containment, without
        # reading the outside file.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside_dir = root / "outside-meta-dir"
            outside_dir.mkdir()
            (outside_dir / "metadata.json").write_text(
                json.dumps(valid_metadata(operator="LEAKMARKER-dir")),
                encoding="utf-8",
            )
            run_dir = root / "results" / "raw" / VALID_RUN_ID
            run_dir.mkdir(parents=True)
            try:
                (run_dir / "linkdir").symlink_to(
                    outside_dir, target_is_directory=True
                )
            except OSError as exc:  # pragma: no cover - no symlink support
                self.skipTest(f"symlinks unavailable: {exc}")
            errors = check_evidence.validate_metadata_file(
                run_dir / "linkdir" / "metadata.json",
                run_dir_name=VALID_RUN_ID,
            )
            joined = "\n".join(errors)
            self.assertTrue(
                any("metadata.json escapes the run directory" in e for e in errors),
                errors,
            )
            self.assertNotIn("LEAKMARKER", joined)

    def test_symlinked_run_directory_rejected_by_check_root(self):
        # A run directory entry that is a symlink to a directory outside
        # results/raw must not let checkout validation read (and pass)
        # metadata/artifacts from outside the evidence store.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside_run = root / "outside-run"
            outside_run.mkdir()
            (outside_run / "metadata.json").write_text(
                json.dumps(valid_metadata(operator="LEAKMARKER-rundir")),
                encoding="utf-8",
            )
            (outside_run / "ping.log").write_bytes(PING_LOG_BYTES)
            raw = root / "results" / "raw"
            raw.mkdir(parents=True)
            try:
                (raw / VALID_RUN_ID).symlink_to(
                    outside_run, target_is_directory=True
                )
            except OSError as exc:  # pragma: no cover - no symlink support
                self.skipTest(f"symlinks unavailable: {exc}")
            errors, _ = check_evidence.check_root(root)
            joined = "\n".join(errors)
            self.assertTrue(
                any("metadata.json escapes the run directory" in e for e in errors),
                errors,
            )
            self.assertNotIn("LEAKMARKER", joined)

    def test_artifact_hashing_streams_in_chunks(self):
        # >1 MiB so the default chunk size reads it in several chunks;
        # read_bytes (whole-file load) must never be used on this path.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = b"0123456789abcdef" * (200 * 1024)
            metadata = valid_metadata(
                artifacts=[
                    {
                        "path": "big.log",
                        "sha256": hashlib.sha256(content).hexdigest(),
                        "bytes": len(content),
                    }
                ]
            )
            run_dir = write_run(root, VALID_RUN_ID, metadata)
            (run_dir / "big.log").write_bytes(content)
            boom = AssertionError("artifact loaded whole into memory")
            with mock.patch.object(Path, "read_bytes", side_effect=boom):
                errors = check_evidence.validate_metadata(
                    metadata, run_dir_name=VALID_RUN_ID, run_dir=run_dir
                )
            self.assertEqual(errors, [])
            (run_dir / "big.log").write_bytes(content[:-1] + b"X")
            with mock.patch.object(Path, "read_bytes", side_effect=boom):
                errors = check_evidence.validate_metadata(
                    metadata, run_dir_name=VALID_RUN_ID, run_dir=run_dir
                )
            self.assertTrue(any("sha256" in e for e in errors), errors)

    def test_git_blob_hashing_streams_in_chunks(self):
        # Artifact absent from disk but committed: the git fallback must
        # stream `git show` output in chunks, not load the blob whole.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_repo(root)
            content = b"fedcba9876543210" * (200 * 1024)
            metadata = valid_metadata(
                artifacts=[
                    {
                        "path": "ping.log",
                        "sha256": hashlib.sha256(content).hexdigest(),
                        "bytes": len(content),
                    }
                ]
            )
            run_dir = write_run(root, VALID_RUN_ID, metadata)
            (run_dir / "ping.log").write_bytes(content)
            _commit_all(root, "big artifact")
            (run_dir / "ping.log").unlink()
            boom = AssertionError("artifact loaded whole into memory")
            with mock.patch.object(Path, "read_bytes", side_effect=boom):
                errors = check_evidence.validate_metadata(
                    metadata, run_dir_name=VALID_RUN_ID, run_dir=run_dir
                )
            self.assertEqual(errors, [])
            wrong = valid_metadata(
                artifacts=[
                    {"path": "ping.log", "sha256": "c" * 64, "bytes": len(content)}
                ]
            )
            with mock.patch.object(Path, "read_bytes", side_effect=boom):
                errors = check_evidence.validate_metadata(
                    wrong, run_dir_name=VALID_RUN_ID, run_dir=run_dir
                )
            self.assertTrue(any("sha256" in e for e in errors), errors)

    def test_schema_constants_match_validator(self):
        schema_path = (
            Path(__file__).resolve().parents[2] / "results" / "metadata.schema.json"
        )
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(list(check_evidence.REQUIRED_FIELDS), schema["required"])
        self.assertEqual(
            check_evidence.RUN_ID_RE.pattern,
            schema["properties"]["run_id"]["pattern"],
        )
        self.assertEqual(
            list(check_evidence.EXPERIMENTS),
            schema["properties"]["experiment_id"]["enum"],
        )
        self.assertEqual(
            check_evidence.GIT_COMMIT_RE.pattern,
            schema["properties"]["git_commit"]["pattern"],
        )
        self.assertEqual(schema["properties"]["artifacts"]["minItems"], 1)
        def ungrouped(pattern: str) -> str:
            return pattern.replace("(", "").replace(")", "")

        self.assertEqual(
            ungrouped(check_evidence._RFC3339_RE.pattern),
            ungrouped(schema["properties"]["started_utc"]["pattern"]),
        )

    def test_empty_store_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "results" / "raw"
            raw.mkdir(parents=True)
            (raw / ".gitkeep").touch()
            errors, count = check_evidence.check_root(root)
            self.assertEqual(errors, [])
            self.assertEqual(count, 0)

    def test_check_root_valid_and_invalid_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = write_run(root, VALID_RUN_ID, valid_metadata())
            (run_dir / "ping.log").write_bytes(PING_LOG_BYTES)
            errors, count = check_evidence.check_root(root)
            self.assertEqual((errors, count), ([], 1))

            write_run(
                root,
                "20261212T130000Z-e01-r01",
                valid_metadata(run_id="20261212T130000Z-e01-r01",
                               experiment_id="E03",
                               started_utc="2026-12-12T13:00:00Z"),
            )
            errors, count = check_evidence.check_root(root)
            self.assertEqual(count, 2)
            self.assertTrue(any("does not match" in e for e in errors), errors)


class TestCollectEvidencePublication(unittest.TestCase):
    """Collector integration: a capture vanishing before the live
    publication check must fail require-present validation and roll
    back, instead of publishing metadata hashing absent bytes; and
    metadata.json must not be visible to checkout readers before the
    commit point (staged rename, or live validation + atomic link)."""

    # Delegates to the real validator; when the env var below names a
    # file, it deletes that file right after the staged-copy
    # validation returns — i.e. an in-place capture disappearing
    # between staged validation and live validation, deterministically.
    # When COLLECTOR_TEST_RECORD_VISIBILITY names a file, it records —
    # at each live-run validation (not the staged one) — whether
    # metadata.json / the hidden temporary metadata file existed in
    # the run directory at that moment.
    WRAPPER = '''
import importlib.util
import json
import os
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location("check_evidence_real", __REAL__)
_real = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_real)


def validate_metadata(data, run_dir_name=None, run_dir=None, **kwargs):
    record = os.environ.get("COLLECTOR_TEST_RECORD_VISIBILITY")
    if record and run_dir is not None and ".tmp-" not in Path(run_dir).name:
        run_path = Path(run_dir)
        payload = {
            "metadata_exists": (run_path / "metadata.json").exists(),
            "temp_metadata_exists": bool(
                list(run_path.glob(".metadata.json.*.tmp"))
            ),
        }
        Path(record).write_text(json.dumps(payload), encoding="utf-8")
    errors = _real.validate_metadata(
        data, run_dir_name=run_dir_name, run_dir=run_dir, **kwargs
    )
    target = os.environ.get("COLLECTOR_TEST_DELETE_ON_STAGED_VALIDATION")
    if target and run_dir is not None and ".tmp-" in Path(run_dir).name:
        Path(target).unlink(missing_ok=True)
    return errors


def main(argv=None):
    return _real.main(argv)


if __name__ == "__main__":
    sys.exit(main())
'''

    def run_collector(
        self,
        tmp: Path,
        *,
        delete_capture: bool = False,
        unrelated_invalid: bool = False,
        source_mode: int | None = None,
        in_place: bool = True,
        umask: int | None = None,
        record_visibility: bool = False,
    ):
        repo = TOOLS_DIR.parent
        (tmp / "harness").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            repo / "harness" / "collect_evidence.sh",
            tmp / "harness" / "collect_evidence.sh",
        )
        (tmp / "tools").mkdir(parents=True, exist_ok=True)
        real_validator = repo / "tools" / "check_evidence.py"
        (tmp / "tools" / "check_evidence.py").write_text(
            self.WRAPPER.replace("__REAL__", repr(str(real_validator))),
            encoding="utf-8",
        )
        run_dir = tmp / "results" / "raw" / VALID_RUN_ID
        capture = run_dir / "capture.pcap"
        if in_place:
            run_dir.mkdir(parents=True, exist_ok=True)
            capture.write_bytes(b"pcap-bytes\n")
        if unrelated_invalid:
            # A metadata-less directory elsewhere in results/raw: a
            # checkout-wide scan would reject it, but it must not fail
            # publication of this (valid) run.
            (tmp / "results" / "raw" / "unrelated-invalid").mkdir(
                parents=True, exist_ok=True
            )
        external = tmp / "external"
        external.mkdir(exist_ok=True)
        ping_log = external / "ping.log"
        ping_log.write_bytes(PING_LOG_BYTES)
        if source_mode is not None:
            ping_log.chmod(source_mode)
        env = {
            **os.environ,
            "HYPOTHESIS": "H1",
            "OPERATOR": "tester",
            "PFSENSE_VERSION": "2.7.2",
            "CONFIG_SHA256_FW1": "a" * 64,
            "CONFIG_SHA256_FW2": "b" * 64,
            "SNAPSHOT": "ha-working",
            "GIT_COMMIT": "0123abc",
        }
        env.pop("COLLECTOR_TEST_DELETE_ON_STAGED_VALIDATION", None)
        env.pop("COLLECTOR_TEST_RECORD_VISIBILITY", None)
        if delete_capture:
            env["COLLECTOR_TEST_DELETE_ON_STAGED_VALIDATION"] = str(capture)
        if record_visibility:
            env["COLLECTOR_TEST_RECORD_VISIBILITY"] = str(
                tmp / "visibility.json"
            )
        artifact_args = [str(ping_log)]
        if in_place:
            artifact_args.insert(0, str(capture))
        run_kwargs: dict = {}
        if umask is not None:
            run_kwargs["preexec_fn"] = lambda: os.umask(umask)
        result = subprocess.run(
            [
                "bash",
                str(tmp / "harness" / "collect_evidence.sh"),
                "E03",
                VALID_RUN_ID,
                *artifact_args,
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            **run_kwargs,
        )
        return result, run_dir, capture

    def test_missing_capture_at_publication_fails_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, run_dir, capture = self.run_collector(
                Path(tmp), delete_capture=True
            )
            output = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn("live run would not validate", output)
            self.assertIn("file missing", output)
            # Rolled back: no metadata, no copied external artifact,
            # no staging directory — the run-id stays retryable. The
            # capture itself is gone (deleted by the simulation).
            self.assertFalse((run_dir / "metadata.json").exists(), output)
            self.assertFalse((run_dir / "ping.log").exists(), output)
            self.assertFalse(capture.exists(), output)
            self.assertEqual(
                list((Path(tmp) / "results").glob(f".{VALID_RUN_ID}.tmp-*")),
                [],
                output,
            )
            # The hidden temporary metadata file is rolled back too:
            # nothing collector-owned is left in the run directory.
            self.assertEqual(
                list(run_dir.glob(".metadata.json.*.tmp")), [], output
            )

    def test_present_capture_publishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, run_dir, capture = self.run_collector(
                Path(tmp), delete_capture=False
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertTrue((run_dir / "metadata.json").exists(), output)
            self.assertTrue((run_dir / "ping.log").exists(), output)
            self.assertTrue(capture.exists(), output)

    def test_rolled_back_run_is_retryable(self):
        # After a live-validation rollback (capture vanished), the same
        # run-id can be collected again once the capture is restored:
        # no metadata, copy, or temporary file blocks the retry.
        with tempfile.TemporaryDirectory() as tmp:
            result, _run_dir, _capture = self.run_collector(
                Path(tmp), delete_capture=True
            )
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            result, run_dir, capture = self.run_collector(
                Path(tmp), delete_capture=False
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertTrue((run_dir / "metadata.json").exists(), output)
            self.assertTrue((run_dir / "ping.log").exists(), output)
            self.assertTrue(capture.exists(), output)
            self.assertEqual(
                list(run_dir.glob(".metadata.json.*.tmp")), [], output
            )

    def test_metadata_invisible_until_live_validation_commits(self):
        # In-place workflow: at live require-present validation time,
        # metadata.json must not exist yet (only the hidden temporary
        # metadata file does), so a concurrent checkout reader can never
        # accept this run and then see the collector retract it. The
        # atomic link after validation is the commit point.
        with tempfile.TemporaryDirectory() as tmp:
            result, run_dir, capture = self.run_collector(
                Path(tmp), record_visibility=True
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            visibility = json.loads(
                (Path(tmp) / "visibility.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                visibility,
                {"metadata_exists": False, "temp_metadata_exists": True},
                output,
            )
            self.assertTrue((run_dir / "metadata.json").exists(), output)
            self.assertTrue((run_dir / "ping.log").exists(), output)
            self.assertTrue(capture.exists(), output)
            # No hidden temporary metadata or staging left behind.
            self.assertEqual(
                list(run_dir.glob(".metadata.json.*.tmp")), [], output
            )
            self.assertEqual(
                list((Path(tmp) / "results").glob(f".{VALID_RUN_ID}.tmp-*")),
                [],
                output,
            )

    def test_new_run_publishes_by_atomic_rename(self):
        # Rename workflow (no pre-existing run directory): the fully
        # validated staged run is renamed into results/raw as the
        # commit point; no staging directory remains and results/raw
        # contains exactly the published run.
        with tempfile.TemporaryDirectory() as tmp:
            result, run_dir, _capture = self.run_collector(
                Path(tmp), in_place=False
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertTrue((run_dir / "metadata.json").exists(), output)
            self.assertTrue((run_dir / "ping.log").exists(), output)
            self.assertEqual(
                list((Path(tmp) / "results").glob(f".{VALID_RUN_ID}.tmp-*")),
                [],
                output,
            )
            self.assertEqual(
                [p.name for p in (Path(tmp) / "results" / "raw").iterdir()],
                [VALID_RUN_ID],
                output,
            )

    def test_private_exclusive_fd_fchmod_failure_cleans_up(self):
        # Regression: if fchmod raises after O_EXCL creation, the fd is
        # closed and the just-created file removed before re-raising, so
        # a retry with the same path is not blocked by a leftover file.
        script = (
            TOOLS_DIR.parent / "harness" / "collect_evidence.sh"
        ).read_text(encoding="utf-8")
        start = script.index("def private_exclusive_fd")
        end = script.index("# Hashes come from the source files", start)
        source = script[start:end].rstrip() + "\n"
        namespace: dict = {"os": os, "Path": Path}
        exec(compile(source, "private_exclusive_fd", "exec"), namespace)  # noqa: S102
        private_exclusive_fd = namespace["private_exclusive_fd"]
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "created.log"
            fd_dir = Path("/proc/self/fd")
            fds_before = (
                len(list(fd_dir.iterdir())) if fd_dir.is_dir() else None
            )
            with mock.patch.object(
                os, "fchmod", side_effect=OSError("fchmod boom")
            ):
                with self.assertRaises(OSError):
                    private_exclusive_fd(target)
            self.assertFalse(target.exists())
            if fds_before is not None:
                self.assertLessEqual(
                    len(list(fd_dir.iterdir())), fds_before
                )
            # Retry at the same path now succeeds, owner-only.
            fd = private_exclusive_fd(target)
            try:
                mode = stat.S_IMODE(os.fstat(fd).st_mode)
            finally:
                os.close(fd)
            self.assertEqual(mode, 0o600)
            self.assertTrue(target.exists())

    def test_unrelated_invalid_directory_does_not_fail_published_run(self):
        # No post-publication checkout-wide scan: a valid run publishes
        # successfully even though another directory in results/raw is
        # invalid (`make check` owns that scan). Its own live
        # require-present check still applies (see the rollback test).
        with tempfile.TemporaryDirectory() as tmp:
            result, run_dir, _capture = self.run_collector(
                Path(tmp), unrelated_invalid=True
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertTrue((run_dir / "metadata.json").exists(), output)
            self.assertTrue((run_dir / "ping.log").exists(), output)
            self.assertTrue(
                (Path(tmp) / "results" / "raw" / "unrelated-invalid").is_dir(),
                output,
            )

    def test_external_copy_permissions_never_widened_by_umask(self):
        # Under umask 022 a private (0600) source must not become a
        # group/other-readable (0644) copy — on the exclusive live-copy
        # path (pre-existing run dir) or the staged/atomic-rename path —
        # and a world-readable (0644) source is copied at 0600 too.
        for in_place in (True, False):
            for source_mode in (0o600, 0o644):
                with self.subTest(in_place=in_place, source_mode=oct(source_mode)):
                    with tempfile.TemporaryDirectory() as tmp:
                        result, run_dir, _capture = self.run_collector(
                            Path(tmp),
                            in_place=in_place,
                            source_mode=source_mode,
                            umask=0o022,
                        )
                        output = result.stdout + result.stderr
                        self.assertEqual(result.returncode, 0, output)
                        copied = run_dir / "ping.log"
                        self.assertTrue(copied.exists(), output)
                        mode = stat.S_IMODE(copied.stat().st_mode)
                        self.assertEqual(mode & 0o077, 0, oct(mode))
                        self.assertEqual(mode, 0o600, oct(mode))
                        meta_mode = stat.S_IMODE(
                            (run_dir / "metadata.json").stat().st_mode
                        )
                        self.assertEqual(meta_mode & 0o077, 0, oct(meta_mode))


class TestCheckEvidencePolicyPure(unittest.TestCase):
    def test_parse_name_status_z_rename(self):
        output = "M\0results/raw/a/metadata.json\0R100\0results/raw/a/x\0results/raw/b/x\0"
        changes = check_evidence_policy.parse_name_status_z(output)
        self.assertEqual(
            changes,
            [
                ("M", "results/raw/a/metadata.json", None),
                ("R100", "results/raw/a/x", "results/raw/b/x"),
            ],
        )

    def test_delete_modify_rename_of_existing_fail(self):
        existing = {VALID_RUN_ID}
        changes = [
            ("D", f"results/raw/{VALID_RUN_ID}/ping.log", None),
            ("M", f"results/raw/{VALID_RUN_ID}/metadata.json", None),
            (
                "R100",
                f"results/raw/{VALID_RUN_ID}/a.log",
                f"results/raw/{VALID_RUN_ID}/b.log",
            ),
        ]
        errors = check_evidence_policy.evaluate_changes(changes, existing, {})
        self.assertEqual(len(errors), 3)

    def test_addition_into_existing_run_fails(self):
        changes = [("A", f"results/raw/{VALID_RUN_ID}/extra.log", None)]
        errors = check_evidence_policy.evaluate_changes(
            changes, {VALID_RUN_ID}, {}
        )
        self.assertTrue(any("existing run" in e for e in errors), errors)

    def test_addition_outside_run_dir_fails(self):
        changes = [("A", "results/raw/stray.txt", None)]
        errors = check_evidence_policy.evaluate_changes(changes, set(), {})
        self.assertTrue(any("new run directory" in e for e in errors), errors)

    def test_new_run_without_metadata_fails(self):
        changes = [("A", f"results/raw/{VALID_RUN_ID}/ping.log", None)]
        errors = check_evidence_policy.evaluate_changes(changes, set(), {})
        self.assertTrue(any("metadata.json" in e for e in errors), errors)

    def test_new_run_with_valid_metadata_passes(self):
        changes = [
            ("A", f"results/raw/{VALID_RUN_ID}/metadata.json", None),
            ("A", f"results/raw/{VALID_RUN_ID}/ping.log", None),
        ]
        errors = check_evidence_policy.evaluate_changes(
            changes, set(), {VALID_RUN_ID: []}
        )
        self.assertEqual(errors, [])

    def test_copy_into_existing_run_fails(self):
        changes = [
            (
                "C100",
                "captures/outside.log",
                f"results/raw/{VALID_RUN_ID}/copied.log",
            )
        ]
        errors = check_evidence_policy.evaluate_changes(
            changes, {VALID_RUN_ID}, {}
        )
        self.assertTrue(any("existing run" in e for e in errors), errors)

    def test_copy_into_new_run_passes_with_valid_metadata(self):
        new_run = "20261213T120000Z-e01-r01"
        changes = [
            ("C100", "captures/outside.log", f"results/raw/{new_run}/copied.log"),
            ("A", f"results/raw/{new_run}/metadata.json", None),
        ]
        errors = check_evidence_policy.evaluate_changes(
            changes, set(), {new_run: []}
        )
        self.assertEqual(errors, [])

    def test_rename_into_existing_run_fails_and_rename_of_existing_fails(self):
        into_existing = [
            ("R100", "notes.txt", f"results/raw/{VALID_RUN_ID}/moved.log")
        ]
        errors = check_evidence_policy.evaluate_changes(
            into_existing, {VALID_RUN_ID}, {}
        )
        self.assertTrue(any("existing run" in e for e in errors), errors)
        from_existing = [
            (
                "R100",
                f"results/raw/{VALID_RUN_ID}/a.log",
                "results/raw/20261213T120000Z-e01-r01/a.log",
            )
        ]
        errors = check_evidence_policy.evaluate_changes(from_existing, {VALID_RUN_ID}, {})
        self.assertTrue(any("rename of existing" in e for e in errors), errors)

    def test_gitkeep_add_and_update_allowed(self):
        for changes in (
            [("A", "results/raw/.gitkeep", None)],
            [("M", "results/raw/.gitkeep", None)],
        ):
            errors = check_evidence_policy.evaluate_changes(changes, set(), {})
            self.assertEqual(errors, [], changes)


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _make_repo(root: Path) -> str:
    """Create a repo with one committed valid run; return the base SHA."""
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "user.name", "Tester")
    (root / "results" / "raw").mkdir(parents=True)
    (root / "results" / "raw" / ".gitkeep").touch()
    run_dir = write_run(root, VALID_RUN_ID, valid_metadata())
    (run_dir / "ping.log").write_text("log\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip()


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", message)


class TestCheckEvidencePolicyGit(unittest.TestCase):
    def _policy_exit(self, root: Path, base: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return check_evidence_policy.main(["--root", str(root), base])

    def test_modifying_existing_run_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            run_dir = root / "results" / "raw" / VALID_RUN_ID
            (run_dir / "ping.log").write_text("tampered\n", encoding="utf-8")
            _commit_all(root, "tamper")
            self.assertEqual(self._policy_exit(root, base), 1)

    def test_deleting_existing_run_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            run_dir = root / "results" / "raw" / VALID_RUN_ID
            (run_dir / "metadata.json").unlink()
            _commit_all(root, "delete")
            self.assertEqual(self._policy_exit(root, base), 1)

    def test_adding_new_valid_run_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            new_run = "20261213T120000Z-e01-r01"
            new_dir = write_run(
                root,
                new_run,
                valid_metadata(run_id=new_run, experiment_id="E01",
                               started_utc="2026-12-13T12:00:00Z"),
            )
            (new_dir / "ping.log").write_bytes(PING_LOG_BYTES)
            _commit_all(root, "new run")
            self.assertEqual(self._policy_exit(root, base), 0)

    def test_adding_new_run_with_invalid_metadata_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            new_run = "20261213T120000Z-e01-r01"
            write_run(root, new_run, valid_metadata(
                run_id=new_run, experiment_id="E02",
                started_utc="2026-12-13T12:00:00Z"))
            _commit_all(root, "bad run")
            self.assertEqual(self._policy_exit(root, base), 1)

    def test_strict_invalid_ref_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_repo(root)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    check_evidence_policy.main(
                        ["--root", str(root), "--strict", "no-such-ref-xyz"]
                    ),
                    1,
                )
                # Non-strict keeps the local-use skip for a bogus ref.
                self.assertEqual(
                    check_evidence_policy.main(
                        ["--root", str(root), "no-such-ref-xyz"]
                    ),
                    0,
                )
                # Strict still skips the all-zero first-push base.
                self.assertEqual(
                    check_evidence_policy.main(
                        ["--root", str(root), "--strict", "0" * 40]
                    ),
                    0,
                )

    def test_env_require_base_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_repo(root)
            with mock.patch.dict(os.environ, {"EVIDENCE_REQUIRE_BASE": "1"}):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(
                        check_evidence_policy.main(
                            ["--root", str(root), "no-such-ref-xyz"]
                        ),
                        1,
                    )

    def test_merge_base_pr_semantics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            _git(root, "branch", "-M", "main")
            _git(root, "checkout", "-qb", "feature")
            new_run = "20261213T120000Z-e01-r01"
            new_dir = write_run(
                root,
                new_run,
                valid_metadata(run_id=new_run, experiment_id="E01",
                               started_utc="2026-12-13T12:00:00Z"),
            )
            (new_dir / "ping.log").write_bytes(PING_LOG_BYTES)
            _commit_all(root, "feature run")
            _git(root, "checkout", "-q", "main")
            main_dir = write_run(
                root,
                "20261214T120000Z-e02-r01",
                valid_metadata(run_id="20261214T120000Z-e02-r01",
                               experiment_id="E02",
                               started_utc="2026-12-14T12:00:00Z"),
            )
            (main_dir / "ping.log").write_bytes(PING_LOG_BYTES)
            _commit_all(root, "main run")
            main_tip = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
            ).strip()
            _git(root, "checkout", "-q", "feature")
            with contextlib.redirect_stdout(io.StringIO()):
                # Two-dot vs the advanced main tip sees the main-only run
                # as deleted; three-dot (merge-base) does not.
                self.assertEqual(
                    check_evidence_policy.main(["--root", str(root), main_tip]), 1
                )
                self.assertEqual(
                    check_evidence_policy.main(
                        ["--root", str(root), "--strict", "--merge-base", main_tip]
                    ),
                    0,
                )
            self.assertNotEqual(base, main_tip)

    def test_no_base_ref_skips_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_repo(root)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    check_evidence_policy.main(["--root", str(root)]), 0
                )
                self.assertEqual(
                    check_evidence_policy.main(
                        ["--root", str(root), "0" * 40]
                    ),
                    0,
                )


class TestCheckHygiene(unittest.TestCase):
    def test_forbidden_paths(self):
        forbidden = [
            "fw1/config.xml",
            "fw1/config.xml.bak",
            "fw1/CONFIG.XML",
            "FW1/Config.Xml.Bak",
            "backups/fw1-config.xml",
            "backups/FW1-CONFIG.XML",
            "snapshots/fw1-base.xml",
            "snapshots/FW2-BASE.XML",
            "images/disk.qcow2",
            "iso/pfSense.iso",
            "disk.img",
            "vm.vdi",
            "vm.vmdk",
            "results/raw/x/capture.pcap",
            "results/raw/x/capture.PCAPNG",
            "infra/ansible/vault.yml",
            "infra/ansible/vault.yaml",
            "infra/ansible/VAULT.YAML",
            ".env",
            "infra/docker/.env",
            ".env.production",
            "app/.ENV.STAGING",
            "secrets.env.local",
        ]
        for path in forbidden:
            self.assertIsNotNone(
                check_hygiene.forbidden_reason(path), path
            )

    def test_allowed_paths(self):
        allowed = [
            "README.md",
            "tools/check_hygiene.py",
            "results/raw/.gitkeep",
            "results/metadata.schema.json",
            "infra/ansible/inventory.example.ini",
            "docs/en/06-evidence-policy.md",
            "infra/kvm/domain-fw1.xml",
            "infra/kvm/domain-fw2.xml",
        ]
        for path in allowed:
            self.assertIsNone(check_hygiene.forbidden_reason(path), path)

    def test_secret_patterns_detected(self):
        # Built by concatenation so this test file does not itself contain
        # a token/key literal that check_hygiene would flag.
        gh_token = "gh" + "p_" + "A" * 36
        aws_key = "AK" + "IA" + "B" * 16
        aws_temp_key = "AS" + "IA" + "C" * 16
        private_key = "-----BEGIN " + "RSA PRIVATE KEY-----"
        self.assertIn("GitHub token (ghp_)", check_hygiene.find_secrets(gh_token))
        self.assertIn("AWS access key ID", check_hygiene.find_secrets(aws_key))
        self.assertIn("AWS access key ID", check_hygiene.find_secrets(aws_temp_key))
        self.assertIn(
            "private key block", check_hygiene.find_secrets(private_key)
        )
        for prefix in ("github_pat_", "gho_", "ghu_", "ghs_", "ghr_"):
            token = "gh" + prefix[2:] + "D" * 36 if prefix != "github_pat_" else "github" + "_pat_" + "D" * 36
            found = check_hygiene.find_secrets(token)
            self.assertTrue(any("GitHub" in name for name in found), (prefix, found))
        slack = "x" + "oxb-" + "1234567890-abcdefghij"
        self.assertIn("Slack token", check_hygiene.find_secrets(slack))
        jwt = "ey" + "J" + "A" * 20 + "." + "ey" + "J" + "B" * 20 + "." + "C" * 20
        self.assertIn("JWT", check_hygiene.find_secrets(jwt))

    def test_clean_text_has_no_secrets(self):
        text = "config.xml hashes only; see docs/en/06-evidence-policy.md\n"
        self.assertEqual(check_hygiene.find_secrets(text), [])

    def test_check_root_requires_results_raw_and_flags_tracked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            errors = check_hygiene.check_root(root, tracked=[])
            self.assertTrue(any("results/raw" in e for e in errors), errors)

            (root / "results" / "raw").mkdir(parents=True)
            (root / "notes.txt").write_text(
                "token: " + "gh" + "p_" + "Z" * 30 + "\n", encoding="utf-8"
            )
            errors = check_hygiene.check_root(
                root, tracked=["notes.txt", "disk.qcow2", "README.md"]
            )
            self.assertTrue(any("disk.qcow2" in e for e in errors), errors)
            self.assertTrue(any("notes.txt" in e for e in errors), errors)

    def test_binary_and_utf16_files_are_scanned_not_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "results" / "raw").mkdir(parents=True)
            token = "gh" + "p_" + "Z" * 30
            # Invalid UTF-8 / latin-1 bytes around an ASCII token.
            (root / "blob.bin").write_bytes(b"\xff\xfe\x00" + token.encode() + b"\x80\x81")
            # UTF-16LE-encoded token.
            (root / "utf16.txt").write_bytes(token.encode("utf-16"))
            errors = check_hygiene.check_root(
                root, tracked=["blob.bin", "utf16.txt"]
            )
            self.assertTrue(any("blob.bin" in e for e in errors), errors)
            self.assertTrue(any("utf16.txt" in e for e in errors), errors)

    def test_tracked_files_fails_closed_outside_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(RuntimeError):
                check_hygiene.tracked_files(root)
            errors = check_hygiene.check_root(root)
            self.assertTrue(any("fail closed" in e for e in errors), errors)


class TestCheckPrMetadata(unittest.TestCase):
    VALID_BODY = (
        "## Linked issue\n\nCloses #3\n\n"
        "## Summary\n\nDo the thing.\n\n"
        "## Verification\n\n`make check` passes.\n"
    )

    def test_valid_pr_passes(self):
        self.assertEqual(
            check_pr_metadata.validate(
                "chore(ci): enforce PR workflow", self.VALID_BODY
            ),
            [],
        )

    def test_scoped_and_experiment_titles_pass(self):
        for title in (
            "feat(harness): add steady-state gate",
            "experiment(e03): protocolise power-off failover",
            "docs: fix address table",
            "perf: speed up collector",
            "style: reformat harness",
            "revert: revert broken collector",
            "test: cover hygiene",
            "ci: pin actions",
            "build: pin ruff",
            "refactor: split validators",
        ):
            self.assertEqual(
                check_pr_metadata.validate(title, self.VALID_BODY), [], title
            )

    def test_non_conventional_title_fails(self):
        errors = check_pr_metadata.validate("updated stuff", self.VALID_BODY)
        self.assertTrue(any("conventional" in e for e in errors), errors)

    def test_missing_linked_issue_fails(self):
        body = "## Summary\n\nx\n\n## Verification\n\ny\n"
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("linked issue" in e for e in errors), errors)

    def test_missing_sections_fail(self):
        errors = check_pr_metadata.validate("fix: x", "Closes #9 and done.")
        self.assertTrue(any("Summary" in e for e in errors), errors)
        self.assertTrue(any("Verification" in e for e in errors), errors)

    def test_empty_title_and_body_fail(self):
        errors = check_pr_metadata.validate(None, None)
        self.assertGreaterEqual(len(errors), 2)

    def test_empty_sections_outside_comments_and_fences_fail(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "## Summary\n\n<!-- TODO: fill in -->\n\n"
            "## Verification\n\n```text\n## Summary is only fenced here\n```\n"
        )
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("Summary" in e and "empty" in e for e in errors), errors)
        self.assertTrue(
            any("Verification" in e and "empty" in e for e in errors), errors
        )

    def test_fenced_headings_do_not_count(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "```markdown\n## Summary\n\nfenced text\n\n"
            "## Verification\n\nfenced text\n```\n"
        )
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("Summary" in e for e in errors), errors)
        self.assertTrue(any("Verification" in e for e in errors), errors)

    def test_issue_outside_linked_issue_section_fails(self):
        body = (
            "## Linked issue\n\nsee the tracker\n\n"
            "## Summary\n\nCloses #3 in prose\n\n"
            "## Verification\n\nran make check\n"
        )
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("linked issue" in e.lower() for e in errors), errors)

    def test_lowercase_linked_issue_keyword_passes(self):
        for keyword in ("closes", "fixes", "resolves", "refs", "CLOSES", "Refs"):
            body = self.VALID_BODY.replace("Closes #3", f"{keyword} #3")
            self.assertEqual(
                check_pr_metadata.validate("fix: x", body), [], keyword
            )

    def test_comment_marker_inside_fence_does_not_hide_following_sections(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "## Summary\n\ntext\n\n"
            "```html\n<!--\n```\n\n"
            "## Verification\n\nran make check\n"
        )
        self.assertEqual(check_pr_metadata.validate("fix: x", body), [])

    def test_shorter_closing_fence_does_not_close_block(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "````markdown\n```\n"
            "## Summary\n\nexample\n\n"
            "## Verification\n\nexample\n"
            "````\n"
        )
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("Summary" in e for e in errors), errors)
        self.assertTrue(any("Verification" in e for e in errors), errors)

    def test_closing_fence_with_trailing_text_does_not_close_block(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "```markdown\n## Summary\n\nexample\n``` trailing\n"
            "## Verification\n\nexample\n```\n"
        )
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("Summary" in e for e in errors), errors)

    def test_longer_closing_fence_closes_block(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "```markdown\n## Summary\n\n"
            "## Verification\n\nexample\n````\n\n"
            "## Summary\n\nreal text\n\n"
            "## Verification\n\nran make check\n"
        )
        self.assertEqual(check_pr_metadata.validate("fix: x", body), [])

    def test_four_space_pseudo_closer_does_not_close_fence(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "```markdown\n## Summary\n\nexample\n\n"
            "    ```\n"
            "## Verification\n\nexample\n```\n"
        )
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("Summary" in e for e in errors), errors)
        self.assertTrue(any("Verification" in e for e in errors), errors)

    def test_four_space_pseudo_opener_does_not_open_fence(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "    ```markdown\n"
            "## Summary\n\nreal text\n\n"
            "## Verification\n\nran make check\n"
            "    ```\n"
        )
        self.assertEqual(check_pr_metadata.validate("fix: x", body), [])

    def test_comment_markers_inside_inline_code_do_not_hide_sections(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "## Summary\n\nHandle `<!--` markers and ``x --> y`` spans.\n\n"
            "## Verification\n\nran make check\n"
        )
        self.assertEqual(check_pr_metadata.validate("fix: x", body), [])

    def test_escaped_backtick_before_code_span_with_comment_marker(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "## Summary\n\nEscaped \\` then `<!--` marker.\n\n"
            "## Verification\n\nran make check\n"
        )
        self.assertEqual(check_pr_metadata.validate("fix: x", body), [])

    def test_real_unterminated_comment_outside_code_still_hides_sections(self):
        body = (
            "## Linked issue\n\nCloses #3\n\n"
            "## Summary\n\ntext <!-- TODO: fill in\n\n"
            "## Verification\n\nran make check\n"
        )
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("Verification" in e for e in errors), errors)

    def test_issue_inside_comment_or_fence_in_section_fails(self):
        body = (
            "## Linked issue\n\n<!-- Closes #3 -->\n\n"
            "## Summary\n\ntext\n\n## Verification\n\ntext\n"
        )
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("linked issue" in e.lower() for e in errors), errors)


def _write_minimal_i18n_root(root: Path) -> None:
    pairs = [
        "README.md",
        "README.fr.md",
        "report/main.en.md",
        "report/main.fr.md",
        "results/README.en.md",
        "results/README.fr.md",
        "CONTRIBUTING.en.md",
        "CONTRIBUTING.fr.md",
        "infra/kvm/README.en.md",
        "infra/kvm/README.fr.md",
        "infra/kvm/golden/README.en.md",
        "infra/kvm/golden/README.fr.md",
        "infra/kvm/provision/README.en.md",
        "infra/kvm/provision/README.fr.md",
    ]
    for rel in pairs:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", encoding="utf-8")
    (root / "docs" / "en").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "fr").mkdir(parents=True, exist_ok=True)


class TestCheckI18n(unittest.TestCase):
    def test_minimal_valid_root_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_i18n_root(root)
            self.assertEqual(check_i18n.check_root(root), [])

    def test_nested_infra_orphans_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_i18n_root(root)
            (root / "infra/kvm/golden/README.fr.md").unlink()
            errors = check_i18n.check_root(root)
            self.assertTrue(any("golden" in e for e in errors), errors)
            # Restore, then orphan the provision twin instead.
            (root / "infra/kvm/golden/README.fr.md").write_text("x\n", encoding="utf-8")
            (root / "infra/kvm/provision/README.en.md").unlink()
            errors = check_i18n.check_root(root)
            self.assertTrue(any("provision" in e for e in errors), errors)

    def test_deleting_both_required_twins_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_i18n_root(root)
            (root / "report/main.en.md").unlink()
            (root / "report/main.fr.md").unlink()
            errors = check_i18n.check_root(root)
            self.assertTrue(any("required pair" in e for e in errors), errors)
            (root / "README.md").unlink()
            (root / "README.fr.md").unlink()
            errors = check_i18n.check_root(root)
            self.assertGreaterEqual(
                sum("required pair" in e for e in errors), 2, errors
            )


class TestCheckRepoDomainXml(unittest.TestCase):
    def _template_text(self, filename: str) -> str:
        path = (
            Path(__file__).resolve().parents[2] / "infra" / "kvm" / filename
        )
        return path.read_text(encoding="utf-8")

    def _validate_mutated(self, filename: str, mutated: str) -> list[str]:
        expectation = check_repo.DOMAIN_EXPECTATIONS[filename]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / filename
            path.write_text(mutated, encoding="utf-8")
            return check_repo.validate_domain_xml(path, expectation)

    def test_real_templates_pass(self):
        for filename, expectation in check_repo.DOMAIN_EXPECTATIONS.items():
            self.assertEqual(
                self._validate_mutated(filename, self._template_text(filename)),
                [],
                filename,
            )

    def test_wrong_name_fails(self):
        text = self._template_text("domain-fw1.xml").replace(
            "<name>fw1</name>", "<name>fw9</name>"
        )
        errors = self._validate_mutated("domain-fw1.xml", text)
        self.assertTrue(any("name" in e for e in errors), errors)

    def test_bridge_order_and_mac_mismatch_fail(self):
        text = self._template_text("domain-fw1.xml")
        swapped = text.replace("br-cloud", "br-swap-tmp").replace(
            "br-lan", "br-cloud"
        ).replace("br-swap-tmp", "br-lan")
        errors = self._validate_mutated("domain-fw1.xml", swapped)
        self.assertTrue(any("bridge" in e for e in errors), errors)
        bad_mac = text.replace("52:54:00:20:01:02", "52:54:00:20:01:99")
        errors = self._validate_mutated("domain-fw1.xml", bad_mac)
        self.assertTrue(any("MAC" in e for e in errors), errors)

    def test_disk_and_nic_slots_fail(self):
        text = self._template_text("domain-fw2.xml")
        bad_disk = text.replace("slot='7'", "slot='8'")
        errors = self._validate_mutated("domain-fw2.xml", bad_disk)
        self.assertTrue(any("virtio disk" in e for e in errors), errors)
        bad_nic = text.replace("slot='5'", "slot='9'")
        errors = self._validate_mutated("domain-fw2.xml", bad_nic)
        self.assertTrue(any("interface 2" in e for e in errors), errors)

    def test_missing_serial_fails(self):
        text = self._template_text("domain-fw1.xml").replace(
            "<serial type='pty'/>", ""
        )
        errors = self._validate_mutated("domain-fw1.xml", text)
        self.assertTrue(any("serial" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
