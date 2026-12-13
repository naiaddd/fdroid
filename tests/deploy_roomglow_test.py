#!/usr/bin/env python3
"""Run Room Glow's deployment path in temporary repositories, without network."""
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import unittest

DEPLOY = Path(os.environ.get('DEPLOY_UNDER_TEST', '/home/jim/dev/stable/fdroid/deploy.sh'))

class RoomGlowDeployTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'fdroid'
        self.app = self.base / 'room-glow'
        self.root.mkdir()
        (self.app / 'app').mkdir(parents=True)
        (self.app / 'signing').mkdir()
        (self.app / 'signing/roomglow.keystore').write_text('test fixture; not a key')
        (self.app / '.gitignore').write_text('signing/\napp/build/\n')
        (self.app / 'app/build.gradle.kts').write_text('versionCode = 2\nversionName = "1.1.0"\n')
        (self.app / 'unrelated.txt').write_text('original\n')
        gradle = self.app / 'gradlew'
        gradle.write_text('''#!/bin/sh
set -eu
if [ "${FAIL_BUILD:-0}" = 1 ]; then exit 42; fi
mkdir -p app/build/outputs/apk/release
printf test-apk > app/build/outputs/apk/release/app-release.apk
''')
        gradle.chmod(0o755)
        for repo in (self.root, self.app):
            self.git(repo, 'init', '-b', 'main')
            self.git(repo, 'config', 'user.name', 'Test')
            self.git(repo, 'config', 'user.email', 'test@example.invalid')
        (self.root / 'apps.json').write_text('{"existing":{"packageName":"example.app","displayName":"Existing"}}\n')
        script = DEPLOY.read_text()
        script = re.sub(r'^ROOMGLOW_VERSION="[^"]*"', 'ROOMGLOW_VERSION="1.1.0"', script, flags=re.M)
        script = re.sub(r'^ROOMGLOW_VERSION_CODE=\d+', 'ROOMGLOW_VERSION_CODE=2', script, flags=re.M)
        script = script.replace('WORKSPACE_DIR="/home/jim/dev/stable/fdroid"', f'WORKSPACE_DIR="{self.root}"')
        script = script.replace('ROOMGLOW_DIR="/home/jim/dev/workbench/room-glow"', f'ROOMGLOW_DIR="{self.app}"')
        script = script.replace('source "$VENV_PATH/bin/activate"', ': # no venv needed in fixture')
        script = script.replace('source ~/.bash_functions', ': # no host shell functions')
        (self.root / 'deploy.sh').write_text(script)
        for repo in (self.root, self.app):
            self.git(repo, 'add', '.')
            self.git(repo, 'commit', '-m', 'fixture')
        (self.app / 'unrelated.txt').write_text('user edit\n')
        remote = self.base / 'remote.git'
        subprocess.run(['git', 'init', '--bare', str(remote)], check=True, capture_output=True)
        self.git(self.root, 'remote', 'add', 'origin', str(remote))
        helper = self.base / 'publish-fixture.sh'
        helper.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$PUBLISH_LOG"\n')
        helper.chmod(0o755)
        self.env = dict(os.environ, RELEASE_HELPER_PATH=str(helper), PUBLISH_LOG=str(self.base / 'published'))

    def git(self, repo, *args):
        return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True, text=True).stdout

    def run_deploy(self, **env):
        return subprocess.run(['bash', str(self.root / 'deploy.sh'), '--icons=skip', 'roomglow', '1', 'Correct colours and add repeats'], env={**self.env, **env}, capture_output=True, text=True)

    def test_full_release_path(self):
        result = self.run_deploy()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        manifest = json.loads((self.root / 'apps.json').read_text())
        self.assertEqual({'packageName': 'au.james.roomglow', 'displayName': 'Room Glow'}, manifest['roomglow'])
        self.assertIn('existing', manifest)
        self.assertIn('versionCode = 3', (self.app / 'app/build.gradle.kts').read_text())
        publication = (self.base / 'published').read_text()
        self.assertIn('roomglow-v1.1.1+3', publication)
        self.assertIn('roomglow.apk', publication)
        self.assertEqual(' M unrelated.txt', self.git(self.app, 'status', '--short').rstrip())
        self.assertEqual(self.git(self.root, 'rev-parse', 'HEAD'), self.git(self.root, 'rev-parse', 'origin/main'))

    def test_missing_signing_key_stops_before_version_change(self):
        (self.app / 'signing/roomglow.keystore').unlink()
        result = self.run_deploy()
        self.assertNotEqual(0, result.returncode)
        self.assertIn('signing key missing', result.stdout)
        self.assertIn('versionCode = 2', (self.app / 'app/build.gradle.kts').read_text())
        self.assertFalse((self.base / 'published').exists())

    def test_failed_build_never_publishes(self):
        result = self.run_deploy(FAIL_BUILD='1')
        self.assertNotEqual(0, result.returncode)
        self.assertIn('Room Glow checks or build failed', result.stdout)
        self.assertFalse((self.base / 'published').exists())

if __name__ == '__main__':
    unittest.main()
