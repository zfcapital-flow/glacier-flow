"""產生可匯入官網 Code Snippets 的套件；內容只有程式，不含會員資料。"""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
php = (root / 'member-watchlists.php').read_text(encoding='utf-8')
php = php.replace('__BRIDGE_JS__', (root / 'bridge.js').read_text(encoding='utf-8'))
code = php.removeprefix('<?php').lstrip()
payload = {'generator': 'Code Snippets v3', 'date_created': '2026-12-02', 'snippets': [{
    'name': '資訊整合系統：會員個人設定同步', 'desc': '以官網登入會員分開儲存自選清單、畫線、指標篩選條件與顯示設定，支援跨裝置、版本衝突保護。取代舊的「會員個人自選清單同步」，舊的要先停用。',
    'code': code, 'tags': ['資訊系統'], 'scope': 'global', 'active': False, 'priority': 10,
}]}
Path(sys.argv[1]).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
