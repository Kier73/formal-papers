import base64
import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import external_navigation as nav


class ExternalNavigationTests(unittest.TestCase):
    def test_manifest_contains_unique_sources(self):
        sources = nav.load_manifest(Path("config/external-sources.json"))
        self.assertEqual(len(sources), 7)
        self.assertEqual(len({item["id"] for item in sources}), 7)
        by_id = {item["id"]: item for item in sources}
        self.assertEqual(by_id["kier73-math-fork"]["upstream"], "openai/math")
        self.assertEqual(by_id["kier73-formal-math-fork"]["upstream"], "anthropics/formal-math")
        self.assertEqual(by_id["kier73-formal-papers-fork"]["upstream"], "google-deepmind/formal-papers")

    def test_rejects_non_api_host(self):
        with self.assertRaises(nav.NavigationError):
            nav._request_json("https://example.com/repos/a/b")

    def test_rejects_api_paths_outside_repository_scope(self):
        with self.assertRaises(nav.NavigationError):
            nav._request_json("https://api.github.com/user")

    def test_rejects_dot_segments_in_repository(self):
        with self.assertRaises(nav.NavigationError):
            nav.inspect_source({"id": "bad", "repository": "../repo"})

    def test_rejects_invalid_repository_syntax(self):
        with self.assertRaises(nav.NavigationError):
            nav.inspect_source({"id": "bad", "repository": "https://example.com/a/b"})

    def test_readme_hash_and_excerpt_are_recorded(self):
        content = b"# Example\n\nA small formal project.\n"
        payload = {
            "type": "file",
            "encoding": "base64",
            "content": base64.b64encode(content).decode("ascii"),
            "sha": "b" * 40,
        }
        with patch.object(nav, "_request_json", return_value=payload) as request:
            record = nav._readme_record("owner/repo", None, "a" * 40)
        self.assertIn("?ref=" + "a" * 40, request.call_args.args[0])
        self.assertEqual(record["sha256"], hashlib.sha256(content).hexdigest())
        self.assertEqual(record["blob_sha"], "b" * 40)
        self.assertEqual(record["observed_commit"], "a" * 40)
        self.assertIn("A small formal project.", record["excerpt"])

    def test_index_digest_is_deterministically_recomputable(self):
        fake = {
            "source_id": "example",
            "source_kind": "research",
            "description": "fixture",
            "repository": "owner/repo",
            "upstream_repository": None,
            "local_fork_repository": None,
            "repository_url": "https://github.com/owner/repo",
            "visibility": "public",
            "default_branch": "main",
            "observed_commit": "a" * 40,
            "last_pushed_at": None,
            "license": {"spdx_id": "MIT", "name": "MIT"},
            "stars_at_observation": 1,
            "readme": {"path": "README.md", "blob_sha": "b", "observed_commit": "a" * 40, "size_bytes": 1, "sha256": "c", "excerpt": "fixture"},
            "assessment": {"status": "unreviewed", "proof_status": "not_assessed", "semantic_fidelity": "not_assessed", "note": "not verified"},
        }
        with patch.object(nav, "load_manifest", return_value=[{"id": "example"}]), patch.object(nav, "inspect_source", return_value=fake):
            result = nav.build_index(Path("unused"))
        claimed = result.pop("index_sha256")
        canonical = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.assertEqual(claimed, hashlib.sha256(canonical).hexdigest())

    def test_manifest_rejects_dangling_fork_relationships(self):
        payload = {"schema": "kier73.external-navigation.sources.v1", "sources": [{"id": "a", "repository": "owner/repo", "upstream": "missing/repo"}]}
        with patch.object(Path, "read_text", return_value=json.dumps(payload)):
            with self.assertRaises(nav.NavigationError):
                nav.load_manifest(Path("unused"))

    def test_manifest_rejects_invalid_source_ids_and_repositories(self):
        payload = {"schema": "kier73.external-navigation.sources.v1", "sources": [{"id": "../bad", "repository": "owner/repo"}]}
        with patch.object(Path, "read_text", return_value=json.dumps(payload)):
            with self.assertRaises(nav.NavigationError):
                nav.load_manifest(Path("unused"))

    def test_index_record_preserves_upstream_and_fork_links(self):
        metadata = {"full_name": "Kier73/math", "private": False, "default_branch": "main", "pushed_at": None, "license": None, "stargazers_count": 0, "html_url": "https://github.com/Kier73/math"}
        commit = {"sha": "a" * 40}
        readme = {"path": "README.md", "blob_sha": "b" * 40, "observed_commit": "a" * 40, "size_bytes": 1, "sha256": "c" * 64, "excerpt": "fixture"}
        source = {"id": "kier73-math-fork", "repository": "Kier73/math", "upstream": "openai/math", "kind": "local-fork-observation"}
        with patch.object(nav, "_request_json", side_effect=[metadata, commit, {"type": "file", "encoding": "base64", "content": base64.b64encode(b"x").decode("ascii"), "sha": "b" * 40}]):
            record = nav.inspect_source(source)
        self.assertEqual(record["upstream_repository"], "openai/math")
        self.assertIsNone(record["local_fork_repository"])

    def test_private_sources_are_rejected(self):
        metadata = {"full_name": "owner/repo", "private": True, "default_branch": "main"}
        with patch.object(nav, "_request_json", return_value=metadata):
            with self.assertRaises(nav.NavigationError):
                nav.inspect_source({"id": "private", "repository": "owner/repo"})


if __name__ == "__main__":
    unittest.main()
