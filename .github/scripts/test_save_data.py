"""用本機裸倉庫重現遠端前進、推送競爭與真正衝突。"""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import save_data


class SaveDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.remote = self.root / 'remote.git'
        self.first = self.root / 'first'
        self.second = self.root / 'second'
        self.g(self.root, 'init', '--bare', '--initial-branch=main', str(self.remote))
        self.g(self.root, 'clone', str(self.remote), str(self.first))
        self.configure(self.first)
        self.write(self.first, 'data/market.json', '{"date":"2026-11-27"}\n')
        self.write(self.first, 'data/history.json', '{"old":1}\n')
        self.write(self.first, 'data/_policy/items.json', '[]\n')
        self.write(self.first, 'src/config.py', 'original = True\n')
        self.g(self.first, 'add', '.')
        self.g(self.first, 'commit', '-m', '初始資料')
        self.g(self.first, 'push', 'origin', 'main')
        self.g(self.root, 'clone', str(self.remote), str(self.second))
        self.configure(self.second)
        self.base = self.g(self.first, 'rev-parse', 'HEAD')

    @staticmethod
    def g(root, *args):
        result = subprocess.run(['git', *args], cwd=root, text=True,
                                encoding='utf-8', errors='replace', capture_output=True)
        if result.returncode:
            raise AssertionError(f'{args}: {result.stderr}')
        return result.stdout.strip()

    def configure(self, root):
        self.g(root, 'config', 'user.name', 'test')
        self.g(root, 'config', 'user.email', 'test@example.invalid')
        self.g(root, 'config', 'core.autocrlf', 'false')

    @staticmethod
    def write(root, name, value):
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value, encoding='utf-8')

    def publish_other(self, name='data/remote.json', value='{"remote":1}\n'):
        self.write(self.second, name, value)
        self.g(self.second, 'add', '.')
        self.g(self.second, 'commit', '-m', '另一輪更新')
        self.g(self.second, 'push', 'origin', 'main')
        return self.g(self.second, 'rev-parse', 'HEAD')

    def remote_file(self, name):
        return self.g(self.root, '--git-dir=' + str(self.remote), 'show', 'main:' + name)

    def save(self, **kwargs):
        return save_data.save(self.first, kwargs.pop('paths', ['data']), '測試更新', delay=0, **kwargs)

    def test_changes_additions_and_deletions_only_commit_data(self):
        self.write(self.first, 'data/market.json', '{"date":"2026-11-30"}\n')
        self.write(self.first, 'data/new.json', '{"new":1}\n')
        (self.first / 'data/history.json').unlink()
        self.write(self.first, 'src/config.py', 'generated = True\n')
        self.g(self.first, 'add', 'src/config.py')
        old_index = self.g(self.first, 'write-tree')
        result = self.save()
        self.assertEqual(self.remote_file('data/market.json'), '{"date":"2026-11-30"}')
        self.assertEqual(self.remote_file('data/new.json'), '{"new":1}')
        self.assertEqual(self.remote_file('src/config.py'), 'original = True')
        self.assertNotIn('data/history.json', self.g(self.root, '--git-dir=' + str(self.remote), 'ls-tree', '-r', '--name-only', 'main'))
        self.assertEqual(self.g(self.first, 'write-tree'), old_index)
        self.assertEqual(self.g(self.first, 'rev-parse', 'HEAD'), self.base)
        self.assertEqual(self.g(self.root, '--git-dir=' + str(self.remote), 'rev-parse', result + '^'), self.base)

    def test_remote_advanced_preserves_its_data_and_source(self):
        self.write(self.first, 'data/market.json', '{"date":"2026-11-30"}\n')
        self.write(self.second, 'src/config.py', 'remote_fix = True\n')
        parent = self.publish_other()
        result = self.save()
        self.assertEqual(self.remote_file('src/config.py'), 'remote_fix = True')
        self.assertEqual(self.remote_file('data/remote.json'), '{"remote":1}')
        self.assertEqual(self.remote_file('data/history.json'), '{"old":1}')
        self.assertEqual(self.g(self.root, '--git-dir=' + str(self.remote), 'rev-parse', result + '^'), parent)

    def test_push_race_refetches_and_remerges(self):
        self.write(self.first, 'data/market.json', '{"date":"2026-11-30"}\n')
        original = save_data.git
        pushes = []

        def racing(root, *args, **kwargs):
            if args[0] == 'push':
                pushes.append(args)
                if len(pushes) == 1:
                    self.publish_other()
            return original(root, *args, **kwargs)

        with patch.object(save_data, 'git', side_effect=racing):
            self.save()
        self.assertEqual(len(pushes), 2)
        self.assertEqual(self.remote_file('data/remote.json'), '{"remote":1}')
        self.assertEqual(self.remote_file('data/market.json'), '{"date":"2026-11-30"}')

    def test_conflict_preserves_remote_and_leaves_no_rebase_state(self):
        self.write(self.first, 'data/market.json', '{"date":"local"}\n')
        remote = self.publish_other('data/market.json', '{"date":"newer-remote"}\n')
        status = self.g(self.first, 'status', '--porcelain')
        with self.assertRaisesRegex(save_data.SyncError, '重疊的資料'):
            self.save()
        self.assertEqual(self.remote_file('data/market.json'), '{"date":"newer-remote"}')
        self.assertEqual(self.g(self.first, 'status', '--porcelain'), status)
        self.assertFalse((self.first / '.git/rebase-merge').exists())
        self.assertFalse((self.first / '.git/MERGE_HEAD').exists())
        self.assertEqual(self.g(self.root, '--git-dir=' + str(self.remote), 'rev-parse', 'main'), remote)

    def test_temporary_fetch_failure_retries(self):
        self.write(self.first, 'data/new.json', '{}\n')
        original = save_data.git
        fetches = []

        def flaky(root, *args, **kwargs):
            if args[0] == 'fetch':
                fetches.append(args)
                if len(fetches) == 1:
                    return subprocess.CompletedProcess(args, 1, '', '暫時無法連線')
            return original(root, *args, **kwargs)

        with patch.object(save_data, 'git', side_effect=flaky):
            self.save()
        self.assertEqual(len(fetches), 2)
        self.assertEqual(self.remote_file('data/new.json'), '{}')

    def test_push_retry_exhaustion_does_not_change_local_or_remote(self):
        self.write(self.first, 'data/new.json', '{}\n')
        original = save_data.git
        pushes = []

        def rejected(root, *args, **kwargs):
            if args[0] == 'push':
                pushes.append(args)
                return subprocess.CompletedProcess(args, 1, '', '拒絕推送')
            return original(root, *args, **kwargs)

        with patch.object(save_data, 'git', side_effect=rejected):
            with self.assertRaisesRegex(save_data.SyncError, '重試 3 次'):
                self.save(attempts=3)
        self.assertEqual(len(pushes), 3)
        self.assertEqual(self.g(self.first, 'rev-parse', 'HEAD'), self.base)
        self.assertEqual(self.g(self.root, '--git-dir=' + str(self.remote), 'rev-parse', 'main'), self.base)
        self.assertTrue((self.first / 'data/new.json').exists())

    def test_no_changes_and_already_published_do_not_duplicate_commits(self):
        self.assertIsNone(self.save())
        value = '{"date":"2026-11-30"}\n'
        self.write(self.first, 'data/market.json', value)
        parent = self.publish_other('data/market.json', value)
        self.assertEqual(self.save(), parent)
        self.assertEqual(self.g(self.root, '--git-dir=' + str(self.remote), 'rev-parse', 'main'), parent)

    def test_news_scope_does_not_commit_other_data(self):
        self.write(self.first, 'data/market.json', '{"date":"unexpected"}\n')
        self.write(self.first, 'data/_policy/items.json', '["news"]\n')
        self.save(paths=['data/_mediakw', 'data/_policy', 'data/_tr'])
        self.assertEqual(self.remote_file('data/_policy/items.json'), '["news"]')
        self.assertEqual(self.remote_file('data/market.json'), '{"date":"2026-11-27"}')


if __name__ == '__main__':
    unittest.main()

