"""只存回本輪資料差異；每次重試都以最新遠端版本重新合併。

暫存索引與 Git 物件不會改動工作目錄，不使用 pull/rebase/autostash。
因此建置產生的程式設定不會被提交，失敗也不會留下未完成的合併。
"""
from __future__ import annotations

import argparse
from datetime import datetime
import os
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
import time


class SyncError(RuntimeError):
    pass


def git(root, *args, env=None, input=None):
    return subprocess.run(
        ['git', *args], cwd=root, env=env, input=input,
        text=True, encoding='utf-8', errors='replace', capture_output=True,
    )


def checked(root, *args, **kwargs):
    result = git(root, *args, **kwargs)
    if result.returncode:
        # 不輸出遠端 URL、伺服器回應或環境變數，避免洩漏設定。
        raise SyncError(f'Git 指令 {args[0]} 失敗（結束碼 {result.returncode}）')
    return result.stdout.strip()


def commit(root, tree, parent, message):
    return checked(
        root, '-c', 'user.name=flow-bot', '-c',
        'user.email=flow-bot@users.noreply.github.com',
        'commit-tree', tree, '-p', parent, input=message + '\n',
    )


def save(root, paths, label, branch='main', attempts=4, delay=5):
    root = Path(root).resolve()
    if attempts < 1 or delay < 0:
        raise ValueError('重試次數與等待秒數不合法')
    checked(root, 'check-ref-format', 'refs/heads/' + branch)
    for scope in paths:
        p = PurePosixPath(scope)
        if p.is_absolute() or '..' in p.parts or not p.parts or p.parts[0] != 'data':
            raise ValueError('只允許提交 data/ 內的資料')
    base = checked(root, 'rev-parse', 'HEAD')
    base_tree = checked(root, 'rev-parse', 'HEAD^{tree}')
    # 索引以 HEAD 起始，只加指定資料；不帶入原本暫存的程式修改。
    with tempfile.TemporaryDirectory(prefix='flow-data-index-') as tmp:
        env = {**os.environ, 'GIT_INDEX_FILE': str(Path(tmp) / 'index')}
        checked(root, 'read-tree', base, env=env)
        for scope in paths:
            if (root / scope).exists() or checked(root, 'ls-files', '--', scope, env=env):
                checked(root, 'add', '-A', '--', scope, env=env)
        tree = checked(root, 'write-tree', env=env)
    if tree == base_tree:
        print('資料沒有變動，不建立提交', flush=True)
        return None
    message = f'data: {datetime.now():%Y-%m-%d %H:%M} {label}'
    candidate = commit(root, tree, base, message)
    print(f'本輪資料快照 {candidate[:12]}，基準 {base[:12]}', flush=True)
    for attempt in range(1, attempts + 1):
        print(f'存回資料：第 {attempt}/{attempts} 次，以遠端最新版合併', flush=True)
        fetched = git(root, 'fetch', '--no-tags', '--depth=1', 'origin',
                      f'+refs/heads/{branch}:refs/remotes/origin/{branch}')
        if fetched.returncode == 0:
            remote = checked(root, 'rev-parse', 'refs/remotes/origin/' + branch)
            merged = git(root, 'merge-tree', '--write-tree', '--name-only',
                         '--merge-base=' + base, remote, candidate)
            if merged.returncode:
                # 真正衝突不應靠重試覆蓋；原工作目錄與索引保持完整。
                conflicts = []
                for name in merged.stdout.splitlines()[1:]:
                    if not name:
                        break
                    if name.startswith('data/'):
                        conflicts.append(name)
                detail = '；衝突檔案：' + '、'.join(conflicts) if conflicts else ''
                raise SyncError(
                    f'遠端與本輪修改了重疊的資料，停止存回以免覆蓋；'
                    f'資料快照 {candidate}{detail}。工作目錄未進入合併或 rebase 狀態。'
                )
            merged_tree = merged.stdout.splitlines()[0].strip()
            if merged_tree == checked(root, 'rev-parse', remote + '^{tree}'):
                print('遠端已包含本輪資料，不重複提交', flush=True)
                return remote
            outgoing = commit(root, merged_tree, remote, message)
            pushed = git(root, 'push', 'origin', outgoing + ':refs/heads/' + branch)
            if pushed.returncode == 0:
                print(f'資料存回成功：{outgoing[:12]}', flush=True)
                return outgoing
        # 網路或推送競爭時，下次重新 fetch 與合併，不重用舊的合併結果。
        if attempt < attempts:
            wait = delay * attempt
            print(f'存回尚未完成，{wait} 秒後重新同步遠端', flush=True)
            time.sleep(wait)
    raise SyncError(f'存回資料重試 {attempts} 次仍失敗；資料快照 {candidate}，工作目錄保持原樣')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', required=True)
    parser.add_argument('--branch', default='main')
    parser.add_argument('--paths', nargs='+', default=['data'])
    args = parser.parse_args()
    try:
        save(Path(__file__).resolve().parents[2], args.paths, args.label, args.branch)
    except (SyncError, ValueError) as exc:
        parser.exit(1, f'資料存回失敗：{exc}\n')


if __name__ == '__main__':
    main()
