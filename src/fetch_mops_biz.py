# -*- coding: utf-8 -*-
"""全台股「主要經營業務」：MOPS t05st03（公司基本資料）。可續跑，被擋就停 10 分鐘。"""
import json, re, sys, time, html, os
import requests
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
D = str(__import__('pathlib').Path(__file__).resolve().parent.parent / 'data')
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'mops_biz.json')
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130 Safari/537.36"}

rows = json.load(open(os.path.join(D, '_dash', 'five_layer.json'), encoding='utf-8'))
ids = {r['id'] for r in rows}
import selfbuilt
ids |= set(selfbuilt.excluded_ids())
ids = sorted(i for i in ids if re.fullmatch(r'\d{4}', i))
sii = {d['公司代號'] for d in json.load(open(os.path.join(HERE, 'twse_basic.json'), encoding='utf-8'))}
otc = {d['SecuritiesCompanyCode'] for d in json.load(open(os.path.join(HERE, 'tpex_basic.json'), encoding='utf-8'))}

done = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
print('universe', len(ids), 'done', len(done), flush=True)

def parse(text):
    t = re.sub(r'<[^>]+>', '|', text)
    t = re.sub(r'(\|\s*)+', '|', html.unescape(t))
    m = re.search(r'主要經營業務\|(.*?)\|公司成立日期', t, re.S)
    biz = m.group(1).replace('|', '；').strip() if m else ''
    m2 = re.search(r'產業類別\|(.*?)\|', t)
    return biz, (m2.group(1).strip() if m2 else '')

n = 0
for co in ids:
    if co in done:
        continue
    order = ['sii', 'otc', 'rotc'] if co in sii else ['otc', 'sii', 'rotc'] if co in otc else ['sii', 'otc', 'rotc']
    got = None
    for tk in order:
        for attempt in range(6):
            r = None
            try:
                r = requests.post("https://mopsov.twse.com.tw/mops/web/ajax_t05st03", headers=H, timeout=60,
                                  data=dict(encodeURIComponent=1, step=1, firstin=1, off=1, TYPEK=tk, co_id=co))
                r.encoding = 'utf-8'
                txt = r.text
            except Exception as e:
                txt = ''
                print('  err', co, e, flush=True)
            if r is not None and (r.status_code in (403, 429) or 'FOR SECURITY REASONS' in txt.upper()
                                  or '頻繁' in txt or 'Forbidden' in txt):
                print(time.strftime('%H:%M'), 'blocked at', co, '-> sleep 10 min', flush=True)
                time.sleep(600)
                continue
            break
        if '公司名稱' in txt:
            got = parse(txt) + (tk,)
            break
        time.sleep(1.2)
    done[co] = {'biz': got[0], 'cat': got[1], 'mkt': got[2]} if got else {'biz': '', 'cat': '', 'mkt': ''}
    n += 1
    if n % 25 == 0:
        json.dump(done, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False)
        print(time.strftime('%H:%M'), len(done), '/', len(ids), co, (got or [''])[0][:30], flush=True)
    time.sleep(1.5)
json.dump(done, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False)
print('DONE', len(done), 'empty', sum(1 for v in done.values() if not v['biz']), flush=True)
