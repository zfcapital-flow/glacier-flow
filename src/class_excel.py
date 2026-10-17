# -*- coding: utf-8 -*-
"""分類調整表（Excel）——一檔企業一列，產業別各一個分頁。

  data/分類調整.xlsx
    說明          怎麼用
    總表          每一列一家企業，往右排：主分類（金色，可改）、大類、所屬的全部產業別、全部細產業
    設定          兩個小表：產業別 → 大類（金色可改）；要升級成獨立產業別的細產業（金色，每格一個名稱）
    <產業別名稱>  每個產業別一個分頁：每列一家企業（Y 軸）、每欄一個細產業（X 軸），
                  有 ✓ 就是屬於那個細產業。要加、要拿掉，直接改 ✓ 就好；新增企業就在最下面加一列填股號。

改完存檔，下一次每日更新（或 python src/selfbuilt.py）就會套用。
把改過的地方改回原樣（或把金色欄清空）就是取消調整。

  python src/class_excel.py             # 不存在就產生；已存在就不動
  python src/class_excel.py --refresh   # 用最新 MoneyDJ 資料重產，並保留你改過的 ✓、金色欄
  python src/class_excel.py --check     # 檢查目前的調整有沒有填錯（不會改任何東西）

**範圍**：分頁裡的 ✓ 會直接決定「這家企業屬於哪個細產業」，全部頁面都會跟著變；
主分類只影響資金加總（泡泡圖、排行榜、法人資金統計）。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
XLSX = DATA / "分類調整.xlsx"

RESERVED = {"說明", "總表", "設定", "_基準", "_範圍", "_清單"}
EXCL_HEAD = "從頁面排除（填 Y）"
OK_MARKS = {"✓", "V", "Y", "YES", "1", "是", "O", "●", "TRUE"}
_CACHE = {"mtime": None, "val": None}


def _mark(v) -> bool:
    return str(v or "").strip().upper() in OK_MARKS


def _sheet_title(name: str, used: set) -> str:
    t = re.sub(r"[\[\]:*?/\\]", "_", name)[:31] or "_"
    base, i = t, 2
    while t in used or t in RESERVED:
        t = (base[:28] + f"_{i}")
        i += 1
    used.add(t)
    return t


# ───────────────────────── 讀取 ─────────────────────────
def load() -> dict | None:
    """回傳 {"primary", "promote", "super", "members", "universe"}；檔案不存在或讀不了回 None。
      primary   {股號: 產業別}      總表「主分類」金色欄
      promote   [細產業名…]          設定分頁
      super     {產業別: 大類}       設定分頁
      members   {(產業別, 細產業): {股號…}}   各產業別分頁的 ✓
      universe  {股號…}              匯出當時有列在分頁裡的股票（範圍以外的成員不被覆蓋）
    """
    if not XLSX.exists():
        return None
    mt = XLSX.stat().st_mtime
    if _CACHE["mtime"] == mt:
        return _CACHE["val"]
    try:
        import openpyxl
        wb = openpyxl.load_workbook(XLSX, read_only=True, data_only=True)
    except Exception as e:                                   # noqa: BLE001
        print(f"  [注意] 分類調整表讀不了（{e}），略過調整。", flush=True)
        return None
    out = {"primary": {}, "promote": [], "super": {}, "members": {}, "universe": set(), "exclude": set(),
           "merge": {}}
    try:
        names = wb.sheetnames
        if "_範圍" in names:
            for r in wb["_範圍"].iter_rows(min_row=1, values_only=True):
                if r and r[0]:
                    out["universe"].add(str(r[0]).strip())
        if "總表" in names:
            rows = list(wb["總表"].iter_rows(min_row=1, values_only=True))
            if rows:
                head = [str(h or "").strip() for h in rows[0]]
                if "股號" in head and "主分類（可改）" in head:
                    i, j = head.index("股號"), head.index("主分類（可改）")
                    k = head.index(EXCL_HEAD) if EXCL_HEAD in head else None
                    for r in rows[1:]:
                        sid = str(r[i] or "").strip()
                        v = str(r[j] or "").strip() if len(r) > j else ""
                        if sid and v:
                            out["primary"][sid] = v
                        if sid and k is not None and len(r) > k and _mark(r[k]):
                            out["exclude"].add(sid)
        if "設定" in names:
            rows = list(wb["設定"].iter_rows(min_row=1, values_only=True))
            if rows:
                head = [str(h or "").strip() for h in rows[0]]
                if "產業別" in head and "大類（可改）" in head:
                    i, j = head.index("產業別"), head.index("大類（可改）")
                    for r in rows[1:]:
                        a = str(r[i] or "").strip() if len(r) > i else ""
                        b = str(r[j] or "").strip() if len(r) > j else ""
                        if a and b:
                            out["super"][a] = b
                if "合併前產業別" in head and "合併成（可改）" in head:
                    i, j = head.index("合併前產業別"), head.index("合併成（可改）")
                    for r in rows[1:]:
                        a = str(r[i] or "").strip() if len(r) > i else ""
                        b = str(r[j] or "").strip() if len(r) > j else ""
                        if a and b and a != b:
                            out["merge"][a] = b
                if "升級為獨立產業別的細產業（每格一個）" in head:
                    k = head.index("升級為獨立產業別的細產業（每格一個）")
                    for r in rows[1:]:
                        v = str(r[k] or "").strip() if len(r) > k else ""
                        if v:
                            out["promote"].append(v)
        for sn in names:
            if sn in RESERVED:
                continue
            rows = list(wb[sn].iter_rows(min_row=1, values_only=True))
            if not rows:
                continue
            head = [str(h or "").strip() for h in rows[0]]
            if "股號" not in head:
                continue
            ic = head.index("股號")
            # 欄標題 = 「細產業名稱」；若同名會寫成「名稱｜代碼」，這裡只取名稱
            cols = {}
            for c, h in enumerate(head):
                if c <= ic + 1 or not h:
                    continue
                cols[c] = h.split("｜")[0]
            real = sn          # 分頁名稱就是產業別；被截短／換字的由 _基準 還原（見下）
            for c, nm in cols.items():
                out["members"].setdefault((real, nm), set())
            for r in rows[1:]:
                sid = str(r[ic] or "").strip() if len(r) > ic else ""
                if not sid:
                    continue
                out["universe"].add(sid)
                for c, nm in cols.items():
                    if len(r) > c and _mark(r[c]):
                        out["members"][(real, nm)].add(sid)
    except Exception as e:                                   # noqa: BLE001
        print(f"  [注意] 分類調整表內容解析失敗（{e}），略過調整。", flush=True)
        return None
    finally:
        try:
            wb.close()
        except Exception:                                    # noqa: BLE001
            pass
    # 分頁名稱經過截短／換字時，用 _基準 還原成真正的產業別名稱
    fixed = {}
    try:
        import openpyxl
        wb2 = openpyxl.load_workbook(XLSX, read_only=True, data_only=True)
        if "_基準" in wb2.sheetnames:
            title_to_sec = {}
            for r in wb2["_基準"].iter_rows(min_row=2, values_only=True):
                if r and r[0] and r[1]:
                    title_to_sec[str(r[0])] = str(r[1])
            for (t, nm), ids in out["members"].items():
                fixed[(title_to_sec.get(t, t), nm)] = ids
        wb2.close()
    except Exception:                                        # noqa: BLE001
        fixed = out["members"]
    out["members"] = fixed or out["members"]
    _CACHE["mtime"], _CACHE["val"] = mt, out
    return out


def _snapshot() -> dict:
    """匯出當時的 MoneyDJ 原始成員：{(產業別, 細產業): {股號…}}（在 _基準 分頁）。"""
    import openpyxl
    wb = openpyxl.load_workbook(XLSX, read_only=True, data_only=True)
    snap = {}
    try:
        if "_基準" in wb.sheetnames:
            for r in wb["_基準"].iter_rows(min_row=2, values_only=True):
                if r and len(r) >= 5 and r[2] and r[3] and r[4]:
                    snap.setdefault((str(r[2]), str(r[3])), set()).add(str(r[4]))
    finally:
        wb.close()
    return snap


# ───────────────────────── 產生 ─────────────────────────
def _web_bundle():
    web = ROOT / "web" / "d"
    s = (web / "core.js").read_text(encoding="utf-8")
    core, _ = json.JSONDecoder().raw_decode(s[s.index("var BUNDLE=") + len("var BUNDLE="):])
    d = core["dates"][-1]
    t = (web / f"{d}.js").read_text(encoding="utf-8")
    day = json.loads(re.search(r"BUNDLE\.days\[[^\]]+\]=(.*);\s*$", t, re.S).group(1))
    return core, day


def export(refresh: bool = False) -> Path:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import mdj_super
    import selfbuilt as sb

    keep = {"primary": {}, "promote": [], "super": {}, "added": {}, "removed": {}, "exclude": set(),
            "merge": {}}
    if XLSX.exists():
        if not refresh:
            return XLSX
        cur = load() or {}
        keep["primary"] = dict(cur.get("primary", {}))
        keep["exclude"] = set(cur.get("exclude", set()))
        keep["merge"] = dict(cur.get("merge", {}))
        keep["promote"] = list(cur.get("promote", []))
        # 跟預設一樣的不算「調整」（舊版把預設值也填進金色欄了），丟掉才不會被當成使用者的調整
        keep["super"] = {k: g for k, g in cur.get("super", {}).items() if mdj_super.TABLE.get(k) != g}
        snap = _snapshot()
        now = cur.get("members", {})
        for key, ids in now.items():
            base = snap.get(key, set())
            if ids - base:
                keep["added"][key] = ids - base
            if base - ids:
                keep["removed"][key] = base - ids
    else:
        try:
            keep["promote"] = list(json.loads((DATA / "sector_promote.json").read_text(encoding="utf-8")))
        except Exception:                                    # noqa: BLE001
            pass

    core, day = _web_bundle()
    names = {sid: a[0] for sid, a in (day.get("stocks") or {}).items() if sid.isdigit() and len(sid) == 4}
    # 已排除的股票不在頁面上，但要留在總表裡；不然「從頁面排除」的標記會在下一次匯出時消失，
    # 下次建置那些股票又會跑回頁面（2026-10-15 隱藏第二輪時發現）。
    try:
        _t = json.loads((DATA / "_tdcc" / "tdcc.json").read_text(encoding="utf-8"))
    except Exception:                                        # noqa: BLE001
        _t = {}
    for _sid in keep["exclude"]:
        if _sid.isdigit() and len(_sid) == 4 and _sid not in names:
            names[_sid] = (_t.get(_sid) or {}).get("name", "")

    base_dir = DATA / "_mdj"
    ind = json.loads((base_dir / "industries.json").read_text(encoding="utf-8"))
    tree = json.loads((base_dir / "tree.json").read_text(encoding="utf-8"))
    parent = {}
    for p in tree:
        parent[p["code"]] = p["name"]
        for k in p["kids"]:
            parent[k[0]] = p["name"]

    # MoneyDJ 純多數決主分類（不套任何調整）
    sb.ADJUST_ON = False
    sb._MDJ = None
    base_primary = dict(sb.load_mdj()["primary"])
    sb.ADJUST_ON = True
    sb._MDJ = None

    # 每個產業別 -> [(細產業名稱, 代碼)]（同名加代碼）
    sec_subs = {}
    for code, (nm, ss) in ind.items():
        p = parent.get(code)
        if p:
            sec_subs.setdefault(p, []).append((nm, code))
    # 新的成員 = MoneyDJ 原始 ∪ 你加的 − 你拿掉的（限匯出範圍內）
    members = {}                              # (產業別, 細產業名) -> set
    base_members = {}
    for p, lst in sec_subs.items():
        for nm, code in lst:
            ss = {i for i in ind[code][1] if i in names}
            base_members[(p, nm)] = set(ss)
            m = set(ss) | keep["added"].get((p, nm), set())
            m -= keep["removed"].get((p, nm), set())
            members[(p, nm)] = m & set(names) | {i for i in keep["added"].get((p, nm), set())}

    subs_of, secs_of = {}, {}
    for (p, nm), ids in members.items():
        for i in ids:
            subs_of.setdefault(i, []).append(nm)
            secs_of.setdefault(i, [])
            if p not in secs_of[i]:
                secs_of[i].append(p)

    sec_names = sorted(sec_subs, key=lambda s: (mdj_super.ORDER.index(mdj_super.TABLE.get(s, "其他"))
                                                if mdj_super.TABLE.get(s, "其他") in mdj_super.ORDER else 99, s))
    all_super = list(mdj_super.ORDER)
    for v in keep["super"].values():
        if v not in all_super:
            all_super.append(v)

    wb = openpyxl.Workbook()
    GOLD = PatternFill("solid", fgColor="F3E3B3")
    HEAD = PatternFill("solid", fgColor="0C2443")
    ON = PatternFill("solid", fgColor="E8F1E4")
    HF = Font(bold=True, color="FFFFFF")
    center = Alignment(horizontal="center", vertical="center")

    def style_head(ws, ncols, gold_cols=()):
        for c in range(1, ncols + 1):
            cell = ws.cell(row=1, column=c)
            gold = c in gold_cols
            cell.font = Font(bold=True, color="000000" if gold else "FFFFFF")
            cell.fill = GOLD if gold else HEAD
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[1].height = 34

    # ── 說明 ──
    ws0 = wb.active
    ws0.title = "說明"
    notes = [
        "分類調整表　資金流向 × 藏鋒選股",
        "",
        "怎麼看",
        "• 總表：每一列一家企業，往右依序是它屬於的產業別、細產業。",
        "• 每個產業別一個分頁：每列一家企業、每欄一個細產業，有 ✓ 就屬於。",
        "",
        "怎麼改",
        "• 把某家企業加進某個細產業：到那個產業別的分頁，在它那一列、那個細產業的欄位打 ✓。",
        "• 拿掉：把 ✓ 刪掉。",
        "• 這家企業不在那個分頁：在最下面新增一列，填股號、再打 ✓。",
        "• 主分類（資金統計算在哪一個產業別）：到「總表」改金色欄「主分類（可改）」，清空＝回到自動。",
        "• 不想在頁面上看到某檔：總表金色欄「從頁面排除（填 Y）」填 Y。只是從這個頁面、族群統計與 LINE 排除，不會動你的 Drive 資料庫。",
        "• 大類與升級：到「設定」分頁。",
        "",
        "存檔後，下一次每日更新（或 python src/selfbuilt.py）就會套用。改完想檢查：python src/class_excel.py --check",
        "改回原樣（或把金色欄清空）＝取消調整。Excel 開著的時候檔案會被鎖住，更新前請先關閉。",
        "",
        "注意",
        "• ✓ 決定的是「屬於哪個細產業」，全部頁面都會跟著變；主分類只影響資金加總（泡泡圖、排行榜、法人資金）。",
        "• 一家企業可以同時屬於很多個細產業（南亞就在塑膠加工、銅箔基板…）。",
    ]
    for i, t in enumerate(notes, 1):
        ws0.cell(row=i, column=1, value=t)
    ws0["A1"].font = Font(bold=True, size=14)
    for r in (3, 7, 17):
        ws0.cell(row=r, column=1).font = Font(bold=True)
    ws0.column_dimensions["A"].width = 120

    # ── 總表 ──
    ws1 = wb.create_sheet("總表")
    max_sec = max((len(v) for v in secs_of.values()), default=1)
    max_sub = max((len(v) for v in subs_of.values()), default=1)
    head = ["股號", "股名", "主分類（可改）", EXCL_HEAD, "MoneyDJ 多數決主分類", "大類"] + \
           [f"產業別{i}" for i in range(1, max_sec + 1)] + [f"細產業{i}" for i in range(1, max_sub + 1)]
    ws1.append(head)
    style_head(ws1, len(head), gold_cols=(3, 4))
    sids = sorted(names)
    for sid in sids:
        prim = keep["primary"].get(sid) or base_primary.get(sid, "")
        eff = prim
        row = [sid, names[sid], keep["primary"].get(sid, ""), "Y" if sid in keep["exclude"] else "",
               base_primary.get(sid, ""),
               keep["super"].get(eff) or mdj_super.TABLE.get(eff, "其他") if eff else ""]
        row += secs_of.get(sid, []) + [""] * (max_sec - len(secs_of.get(sid, [])))
        row += subs_of.get(sid, []) + [""] * (max_sub - len(subs_of.get(sid, [])))
        ws1.append(row)
    for rr in range(2, len(sids) + 2):
        ws1.cell(row=rr, column=3).fill = GOLD
        ws1.cell(row=rr, column=4).fill = GOLD
    ws1.freeze_panes = "C2"
    ws1.auto_filter.ref = f"A1:{get_column_letter(len(head))}{len(sids) + 1}"
    ws1.column_dimensions["A"].width = 8
    ws1.column_dimensions["B"].width = 14
    ws1.column_dimensions["C"].width = 18
    ws1.column_dimensions["D"].width = 18
    ws1.column_dimensions["E"].width = 20
    ws1.column_dimensions["F"].width = 12
    for c in range(7, len(head) + 1):
        ws1.column_dimensions[get_column_letter(c)].width = 16

    # ── 設定 ──
    ws2 = wb.create_sheet("設定")
    ws2.append(["產業別", "目前大類", "大類（可改）", "", "升級為獨立產業別的細產業（每格一個）",
                "", "合併前產業別", "合併成（可改）"])
    style_head(ws2, 8, gold_cols=(3, 5, 8))
    for i, sname in enumerate(sec_names, 2):
        ws2.cell(row=i, column=1, value=sname)
        ws2.cell(row=i, column=2, value=mdj_super.TABLE.get(sname, "其他"))
        # 金色欄預設空白：只有你填了才算調整（左邊「目前大類」是現況，供參考）
        c = ws2.cell(row=i, column=3, value=keep["super"].get(sname, ""))
        c.fill = GOLD
    for i, nm in enumerate(keep["promote"], 2):
        ws2.cell(row=i, column=5, value=nm).fill = GOLD
    for i in range(len(keep["promote"]) + 2, len(keep["promote"]) + 12):
        ws2.cell(row=i, column=5).fill = GOLD
    # 合併產業別：多個產業別在頁面上併成一個（例如醫藥產業、生物科技…併成「生技產業」）。
    # 只改名稱的歸屬，不動細產業；清空＝不合併。
    for i, sname in enumerate(sec_names, 2):
        ws2.cell(row=i, column=7, value=sname)
        ws2.cell(row=i, column=8, value=keep["merge"].get(sname, "")).fill = GOLD
    ws2.freeze_panes = "A2"
    for col, w in zip("ABCDEFGH", (24, 14, 16, 3, 36, 3, 24, 22)):
        ws2.column_dimensions[col].width = w

    # ── 清單（隱藏） ──
    wl = wb.create_sheet("_清單")
    for i, n in enumerate(sec_names, 1):
        wl.cell(row=i, column=1, value=n)
    for i, n in enumerate(all_super, 1):
        wl.cell(row=i, column=2, value=n)
    wl.sheet_state = "hidden"
    dv = DataValidation(type="list", formula1=f"=_清單!$A$1:$A${len(sec_names)}", allow_blank=True)
    dv.showErrorMessage = False
    ws1.add_data_validation(dv)
    dv.add(f"C2:C{len(sids) + 1}")
    dv2 = DataValidation(type="list", formula1=f"=_清單!$B$1:$B${len(all_super)}", allow_blank=True)
    dv2.showErrorMessage = False
    ws2.add_data_validation(dv2)
    dv2.add(f"C2:C{len(sec_names) + 1}")

    # ── 每個產業別一個分頁 ──
    used = set()
    snap_rows = []                            # (分頁, 產業別, 細產業, 股號)
    title_of = {}
    for p in sec_names:
        title = _sheet_title(p, used)
        title_of[p] = title
        ws = wb.create_sheet(title)
        subs = sec_subs[p]
        seen = {}
        headers = []
        for nm, code in subs:
            h = nm if nm not in seen else f"{nm}｜{code}"
            seen[nm] = True
            headers.append((h, nm))
        ws.append(["股號", "股名"] + [h for h, _ in headers])
        style_head(ws, 2 + len(headers))
        ids = sorted({i for (pp, nm) in members if pp == p for i in members[(pp, nm)]})
        for i in ids:
            row = [i, names.get(i, "（新增）")]
            for _, nm in headers:
                row.append("✓" if i in members.get((p, nm), set()) else "")
            ws.append(row)
        for rr in range(2, len(ids) + 2):
            for cc in range(3, 3 + len(headers)):
                ws.cell(row=rr, column=cc).alignment = center
        ws.freeze_panes = "C2"
        ws.column_dimensions["A"].width = 8
        ws.column_dimensions["B"].width = 14
        for cc in range(3, 3 + len(headers)):
            ws.column_dimensions[get_column_letter(cc)].width = 13
        for nm, code in subs:
            for i in base_members[(p, nm)]:
                snap_rows.append((title, p, p, nm, i))

    # ── _基準（隱藏）：匯出當時 MoneyDJ 原始成員，--refresh 與還原用 ──
    wb_ = wb.create_sheet("_基準")
    wb_.append(["分頁", "產業別", "產業別", "細產業", "股號"])
    for t, p, p2, nm, i in snap_rows:
        wb_.append([t, p, p2, nm, i])
    wb_.sheet_state = "hidden"
    wr = wb.create_sheet("_範圍")
    for i in sids:
        wr.append([i])
    wr.sheet_state = "hidden"

    wb.save(XLSX)
    _CACHE.update(mtime=None, val=None)
    return XLSX


# ───────────────────────── 檢查 ─────────────────────────
def check() -> int:
    v = load()
    if v is None:
        print("沒有分類調整表，或讀不了。")
        return 1
    base = _snapshot()
    core, day = _web_bundle()
    mdj = core.get("mdj") or {}
    par = core.get("mdjpar") or {}
    valid_sec = set(par.values()) | set(v["promote"])
    sub_names = {x[0] for x in mdj.values()}
    bad = 0
    add = rem = 0
    for key, ids in v["members"].items():
        b = base.get(key, set())
        add += len(ids - b)
        rem += len(b - ids)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import mdj_super
    n_super = sum(1 for k, g in v["super"].items() if mdj_super.TABLE.get(k) != g)
    print(f"✓ 調整：加入 {add} 筆、拿掉 {rem} 筆　主分類 {len(v['primary'])} 檔　"
          f"細產業升級 {len(v['promote'])} 個　大類調整 {n_super} 個")
    for sid, p in v["primary"].items():
        if p not in valid_sec:
            print(f"  [錯] 股票 {sid} 的主分類「{p}」不是已知的產業別，會被略過")
            bad += 1
    for n in v["promote"]:
        if n not in sub_names:
            print(f"  [錯] 「{n}」不是已知的細產業名稱，升級會被略過")
            bad += 1
    known = set((day.get("stocks") or {}).keys())
    for key, ids in v["members"].items():
        for i in ids:
            if not (i.isdigit() and len(i) == 4):
                print(f"  [錯] 分頁「{key[0]}」裡的股號「{i}」不是 4 碼數字")
                bad += 1
    print("沒有填錯的地方。" if not bad else f"共 {bad} 處需要修正。")
    return 1 if bad else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in a:
        sys.exit(check())
    p = export(refresh="--refresh" in a)
    print(f"分類調整表：{p}")
