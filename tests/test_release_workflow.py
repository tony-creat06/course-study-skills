"""Repository-only workflow checks (excluded from self-contained release ZIP archives)."""
import fnmatch
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReleaseWorkflowIntegrityTests(unittest.TestCase):
    def test_release_workflow_publish_job_passes_explicit_gh_repo(self):
        workflow_path = ROOT / '.github/workflows/release.yml'
        text = workflow_path.read_text(encoding='utf-8')
        marker = '  publish-release:'
        self.assertIn(marker, text)
        publish_block = text.split(marker, 1)[1]
        self.assertIn('GH_REPO: ${{ github.repository }}', publish_block)
        for subcmd in ('gh release view', 'gh release upload', 'gh release create'):
            self.assertIn(subcmd, publish_block)
            idx = publish_block.index(subcmd)
            snippet = publish_block[idx:idx + 180]
            self.assertIn('--repo "$GH_REPO"', snippet, f'{subcmd} must pass --repo "$GH_REPO"')

    def test_release_workflow_excludes_repo_only_tests_from_zip(self):
        workflow_path = ROOT / '.github/workflows/release.yml'
        text = workflow_path.read_text(encoding='utf-8')
        self.assertIn("'test_release_workflow.py'", text)

    def test_release_workflow_verifies_markdown_links_and_zero_skip_js_tests(self):
        for rel_path in ('.github/workflows/ci.yml', '.github/workflows/release.yml'):
            text = (ROOT / rel_path).read_text(encoding='utf-8')
            self.assertIn('SKILL.md', text, rel_path)
            self.assertIn('broken link ->', text, rel_path)
            self.assertIn("re.sub(r'`[^`]+`', '', line)", text, rel_path)
            self.assertIn('tests.test_quiz_behavior', text, rel_path)
            self.assertIn('tests.test_frontend_behavior', text, rel_path)
            self.assertIn('tests.test_student_output', text, rel_path)
        release_text = (ROOT / '.github/workflows/release.yml').read_text(encoding='utf-8')
        self.assertIn('not r.skipped', release_text)
        self.assertIn('windows-records:', release_text)
        self.assertIn('test_record_platform.py', release_text)
        self.assertIn('needs: [verify, windows-records]', release_text)

    def test_release_workflow_tag_glob_matches_semver_tags(self):
        text = (ROOT / '.github/workflows/release.yml').read_text(encoding='utf-8')
        m = re.search(r"tags:\s*\n\s*-\s*['\"]([^'\"]+)['\"]", text)
        self.assertIsNotNone(m, 'release.yml must declare a push.tags pattern')
        pattern = m.group(1)
        self.assertNotIn('+', pattern, 'GitHub Actions tags filter uses glob syntax, not regex +')
        for sample in ('v0.5.0', 'v1.0.0', 'v12.34.56'):
            self.assertTrue(fnmatch.fnmatch(sample, pattern), f'{pattern!r} failed to match {sample!r}')
        self.assertFalse(fnmatch.fnmatch('release-0.5.0', pattern))


if __name__ == '__main__':
    unittest.main(verbosity=2)
