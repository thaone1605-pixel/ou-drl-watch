"""Canh su kien DRL OU, bao Telegram. Chi dung thu vien chuan.
Chay:  python watch.py            (lap mai)
       python watch.py --once     (kiem 1 lan roi thoat)
       python watch.py --selftest (tu kiem logic, khong goi mang)
       python watch.py --once --dk 107 [so]  (DANG KY THAT 1 su kien, de thu tay)
Tren Telegram: bam nut duoi tin bao de dang ky. Hoac go: "ds" (xem cac su kien hien tai),
"dk <ma>" / "dk <ma> <so>" (dang ky; so = lua chon neu su kien nhieu buoi).
"""
import json, os, random, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
STATE = HERE / "state.json"
VN = timezone(timedelta(hours=7))  # GitHub chay gio UTC, phai co dinh gio VN
BASE = "https://renluyensv.ou.edu.vn/20261"  # doi so hoc ky (20261 -> 20262...) trong .env


class NoLogin(Exception):
    pass


def load_env():
    env = {}
    p = HERE / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"')
    return {**env, **os.environ}


UA = {"User-Agent": "Mozilla/5.0"}


def parse_page(html, final=""):
    m = re.search(r'<script[^>]*data-page="app"[^>]*>(.*?)</script>', html, re.S)
    if "/login" in final or not m:
        raise NoLogin("bi day ve trang login")
    return json.loads(m.group(1))["props"]


def get_page(env):
    """GET trang su kien. Tra (props, danh sach Set-Cookie moi)."""
    req = urllib.request.Request(env.get("BASE", BASE) + "/diemrl/dangkysukien",
                                 headers={"Cookie": env["COOKIE"], "Accept": "text/html", **UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return parse_page(r.read().decode("utf-8", "replace"), r.geturl()), r.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 419):
            raise NoLogin(str(e.code))
        raise


def fetch_props(env):
    return get_page(env)[0]


def merge_cookies(cookie, set_cookies):
    jar = dict(p.strip().split("=", 1) for p in cookie.split(";") if "=" in p)
    for c in set_cookies:
        k, v = c.split(";")[0].split("=", 1)
        jar[k.strip()] = v
    return "; ".join(f"{k}={v}" for k, v in jar.items())


def post_dk(env, e, o, huy=False):
    """Gui lenh dang ky (huy=True: HUY dang ky, cung dang du lieu) y nhu nut tren trang (Inertia POST). Tra props trang sau khi gui."""
    cookie = merge_cookies(env["COOKIE"], get_page(env)[1])  # lay XSRF-TOKEN moi
    xsrf = urllib.parse.unquote(dict(p.strip().split("=", 1) for p in cookie.split(";"))["XSRF-TOKEN"])
    body = json.dumps({"iddieu": e["iddieu"], "idcauhoi": e["id"], "idtraloi": o["id"], "d": o["diem"]}).encode()
    req = urllib.request.Request(
        env.get("BASE", BASE) + ("/diemrl/sv_xoadkthamgiask" if huy else "/diemrl/sv_dkthamgiask"), body, method="POST",
        headers={"Cookie": cookie, "X-XSRF-TOKEN": xsrf, "X-Requested-With": "XMLHttpRequest",
                 "Content-Type": "application/json", "Accept": "text/html", **UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # server tra 302 ve trang, kem flash thanh cong/loi
            return parse_page(r.read().decode("utf-8", "replace"), r.geturl())
    except urllib.error.HTTPError as ex:
        raise RuntimeError(f"HTTP {ex.code}")


def vals(x):  # PHP hay tra object {"1":..} thay vi list
    return list(x.values()) if isinstance(x, dict) else (x or [])


def events(props):
    for dieu in vals(props["bdg"]):
        for nhom in vals(dieu.get("NHOM_CAUHOI")):
            for c in vals(nhom.get("CAUHOI")):
                kh = c.get("DOITUONG_KHOAHOC")
                kh = kh if isinstance(kh, list) else str(kh or "").split(",")
                yield {
                    "id": c["ID"],
                    "title": re.sub(r"<[^>]+>", " ", str(c.get("CAUHOI") or "")).strip(),
                    "dieu": dieu.get("STTDIEU"),
                    "iddieu": c.get("IDDIEU"),
                    "bd": c.get("THOIGIANBDDKY"),
                    "kt": c.get("THOIGIANKTDKY"),
                    "ok": c.get("DADUYET") == 1,
                    # du lieu that: SK gioi han khoa co MAKHOA="KT" va SVKHOADCDKY="KT"; SK mo cho tat ca thi MAKHOA=null, SVKHOADCDKY=""
                    "khoa": next((s.strip() for s in (c.get("MAKHOA"), c.get("SVKHOADCDKY"))
                                  if isinstance(s, str) and s.strip() and not s.strip().isdigit()), ""),
                    "khoahoc": [s.strip() for s in map(str, kh) if s.strip()],
                    "diadiem": c.get("DIADIEM") or "",
                    "bdsk": c.get("NGAYBDSK"),
                    "ktsk": c.get("NGAYKTSK"),
                    "gio": c.get("THOIGIANBD") or "",
                    # lua chon dang ky duoc (trang chi hien HT_TRENTKB==1; "Ban to chuc"/"Khong dang ky" bi an)
                    "opts": [{"id": t.get("ID"), "ten": t.get("NOIDUNG"), "diem": t.get("DIEM"), "max": t.get("SOLUONGMAX")}
                             for t in vals(c.get("TRALOI"))
                             if str(t.get("HT_TRENTKB")) == "1" and t.get("DADUYET") == 1],
                }


def eligible(e, user):  # theo D() trong JS cua trang (doan: khoa gioi han so voi madv cua user)
    madv = (user.get("madv") or "").strip()
    if e["khoa"] and madv and e["khoa"] != madv:
        return False
    k = str(user.get("khoahoc") or "").strip()
    return not (e["khoahoc"] and k and k not in e["khoahoc"] and "0" not in e["khoahoc"])


def fmt(ts, hm=True):
    return datetime.fromtimestamp(ts, VN).strftime("%d/%m %H:%M" if hm else "%d/%m") if ts else "?"


def describe(e, user):
    ngay = fmt(e["bdsk"], False) + (f" → {fmt(e['ktsk'], False)}" if e["ktsk"] != e["bdsk"] else "")
    kh = ", ".join(e["khoahoc"]) if e["khoahoc"] and "0" not in e["khoahoc"] else "tất cả khóa"
    diem = " ".join(f"+{p}đ" for p in sorted({o["diem"] for o in e["opts"]}, reverse=True))
    return (f"{e['title']}\n"
            f"Điều {e['dieu']} · {diem}\n"
            f"Tổ chức: {ngay} ({e['gio']}) · {e['diadiem']}\n"
            f"Đăng ký: {fmt(e['bd'], False)} → {fmt(e['kt'], False)} (như trang trường hiển thị)\n"
            f"Dành cho: khoa {e['khoa'] or 'tất cả'}, khóa {kh} → hợp với sếp (khoa {user.get('madv')}, khóa {user.get('khoahoc')})")


def is_open(e, now):
    return bool(e["ok"] and e["bd"] and e["bd"] <= now <= (e["kt"] or 0))


def reg_rows(e):
    """Nut bam duoi tin: 1 lua chon -> dang ky luon; nhieu lua chon (nhieu buoi) -> nut mo danh sach de chon."""
    if not e["opts"]:
        return None
    if len(e["opts"]) == 1:
        return [[(f"✅ Đăng ký +{e['opts'][0]['diem']}đ", f"dk:{e['id']}")]]
    return [[(f"📋 Chọn trong {len(e['opts'])} lựa chọn", f"pick:{e['id']}")]]


def pick_rows(e):
    btns = [(f"{o['ten'][:28]} (+{o['diem']}đ)", f"dk:{e['id']}:{i}") for i, o in enumerate(e["opts"][:40], 1)]
    return [btns[i:i + 2] for i in range(0, len(btns), 2)]


def listing(props):
    """Tin 'ds': cac su kien hop sep, dang mo hoac sap mo, kem nut dang ky cho cai nao con dang ky duoc."""
    now, user, done = props["current_timestamp"], props["auth"]["user"], registered_ids(props)
    lines, rows = [], []
    for e in sorted((e for e in events(props) if eligible(e, user) and (e["kt"] or 0) >= now), key=lambda e: e["bd"] or 0):
        reg = any(o["id"] in done for o in e["opts"])
        st = "✅ đã đăng ký" if reg else ("🟢 đang mở" if is_open(e, now) else "⏳ chưa mở")
        diem = " ".join(f"+{p}đ" for p in sorted({o["diem"] for o in e["opts"]}, reverse=True))
        lines.append(f"{st} · Mã {e['id']} · Điều {e['dieu']} · {diem}\n{e['title']}\n"
                     f"Tổ chức {fmt(e['bdsk'], False)} ({e['gio']}) · {e['diadiem']}\nĐăng ký {fmt(e['bd'], False)} → {fmt(e['kt'], False)}")
        if is_open(e, now) and not reg and (r := reg_rows(e)):
            rows.append([(f"{r[0][0][0]} · {e['title'][:22]}", r[0][0][1])])
    return ("\n\n".join(lines) or "Không có sự kiện nào đang mở hoặc sắp mở hợp với sếp."), rows


def dadk_listing(props):
    """Tin 'dadk': cac su kien sep da dang ky. Trang chi cho huy luc cong dang ky con mo (giong is_open) -> chi co nut Huy khi con mo."""
    now, user, done = props["current_timestamp"], props["auth"]["user"], registered_ids(props)
    lines, rows = [], []
    for e in sorted((e for e in events(props) if eligible(e, user)), key=lambda e: e["bdsk"] or 0):
        for i, o in enumerate(e["opts"], 1):
            if o["id"] not in done:
                continue
            can = is_open(e, now)
            st = f"🟢 còn hủy được đến {fmt(e['kt'])}" if can else "🔒 hết hạn hủy"
            lines.append(f"{st} · Mã {e['id']} · Điều {e['dieu']} · +{o['diem']}đ\n{e['title']} ({o['ten']})\n"
                         f"Tổ chức {fmt(e['bdsk'], False)} ({e['gio']}) · {e['diadiem']}")
            if can:
                rows.append([(f"❌ Hủy · {e['title'][:26]}", f"huy:{e['id']}:{i}")])
    return ("\n\n".join(lines) or "Sếp chưa đăng ký sự kiện nào."), rows


def diff(props, state):
    """So voi lan truoc, tra ve danh sach (tin, nut) can gui. Lan dau chi gui tom tat."""
    now, user, done = props["current_timestamp"], props["auth"]["user"], registered_ids(props)
    evs = [e for e in events(props) if eligible(e, user)]
    first = "seen" not in state
    seen = state.setdefault("seen", {})
    msgs = []
    for e in evs:
        op = is_open(e, now)
        old = seen.get(str(e["id"]))
        rows = reg_rows(e) if op and not any(o["id"] in done for o in e["opts"]) else None
        watched = state.setdefault("watch", [])
        if not first:
            if old is None:
                if not op and e["ok"] and e["opts"] and (e["bd"] or 0) > now:  # chua mo, sap mo -> nut theo doi lich dang ky
                    rows = [[("🔔 Theo dõi lịch đăng ký", f"theo:{e['id']}")]]
                msgs.append((("🟢 SỰ KIỆN MỚI, ĐANG MỞ ĐĂNG KÝ" if op else "🆕 SỰ KIỆN MỚI") + "\n" + describe(e, user), rows))
            elif op and not old["open"] and e["id"] in watched:  # chi bao gio mo cong cho su kien sep bam theo doi
                watched.remove(e["id"])
                msgs.append(("🟢 MỞ CỔNG ĐĂNG KÝ (sếp đang theo dõi)\n" + describe(e, user), rows))
        seen[str(e["id"])] = {"open": op}
    if first:
        n_open = sum(v["open"] for v in seen.values())
        msgs.append((f"Bắt đầu canh: {len(evs)} sự kiện hợp khoa/khóa của sếp, {n_open} đang mở. Nhắn \"ds\" để xem danh sách.", None))
    return msgs


def tg_call(env, method, **p):
    data = urllib.parse.urlencode(p).encode()
    return json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{env['TG_TOKEN']}/{method}", data, timeout=20))


def notify(env, text, rows=None):
    """rows: danh sach hang nut [[(nhan, callback_data), ...], ...] hien duoi tin."""
    print(datetime.now().strftime("%H:%M:%S"), text, flush=True)
    if env.get("TG_TOKEN"):
        p = {"chat_id": env["TG_CHAT_ID"], "text": text}
        if rows:
            p["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in r] for r in rows]})
        tg_call(env, "sendMessage", **p)


def parse_cmd(text):
    """Chu go hoac du lieu nut bam -> ("ds",) | ("dadk",) | ("thoi",) | ("dk"|"pick"|"huy"|"huyok", ma, so|None); khac -> None.
    'dk 107', '/dk 5945 2', 'dk:5945:2' (nut), 'pick:5945' (nut), 'ds' / 'sk', 'dadk', 'huy:5945:1' / 'huyok:5945:1' (nut)."""
    t = (text or "").strip().lower()
    w = t.lstrip("/").replace(":", " ").split()
    if t.endswith("sự kiện đã đăng ký") or w == ["dadk"]:  # nut ban phim duoi o chat
        return ("dadk",)
    if w == ["thoi"]:
        return ("thoi",)
    if (w and w[0] in ("ds", "sk", "list") and len(w) == 1) or t.endswith("danh sách sự kiện"):  # nut ban phim duoi o chat
        return ("ds",)
    if len(w) >= 2 and w[0] in ("dk", "pick", "huy", "huyok", "theo") and w[1].isdigit():
        return w[0], int(w[1]), int(w[2]) if len(w) > 2 and w[2].isdigit() else None


def tg_commands(env, state):
    """Doc lenh + nut bam tu Telegram. CHI nhan tu dung TG_CHAT_ID cua sep, nguoi la nhan bot cung bi bo qua."""
    if not env.get("TG_TOKEN"):
        return []
    out = []
    for u in tg_call(env, "getUpdates", offset=state.get("tg_offset", 0), timeout=0)["result"]:
        state["tg_offset"] = u["update_id"] + 1  # danh dau da doc truoc, loi thi KHONG tu thu lai (tranh dang ky lap)
        cb = u.get("callback_query")
        m = (cb or {}).get("message") or u.get("message") or {}
        if str((m.get("chat") or {}).get("id")) != str(env["TG_CHAT_ID"]):
            continue
        if cb:
            try:  # tat vong xoay tren nut; nut cu qua han thi Telegram bao loi, bo qua
                tg_call(env, "answerCallbackQuery", callback_query_id=cb["id"], text="Đã nhận, đang xử lý")
            except Exception:
                pass
        c = parse_cmd(cb["data"] if cb else m.get("text"))
        if c:
            out.append(c)
    return out


def choose(e, idx, registered):
    """Chon lua chon dang ky. Tra (opt, None) hoac (None, loi de nhan lai)."""
    opts = e["opts"]
    if not opts:
        return None, "Sự kiện này không có lựa chọn đăng ký nào."
    if idx is None and len(opts) == 1:
        idx = 1
    if idx is None:
        return None, "Sự kiện có nhiều lựa chọn, nhắn lại \"dk %s <số>\":\n" % e["id"] + "\n".join(
            f"{i}. {o['ten']} (+{o['diem']}đ)" for i, o in enumerate(opts[:30], 1))
    if not 1 <= idx <= len(opts):
        return None, f"Số {idx} không hợp lệ (có 1–{len(opts)})."
    o = opts[idx - 1]
    if o["id"] in registered:
        return None, f"Sếp đã đăng ký \"{o['ten']}\" rồi."
    return o, None


def registered_ids(props):
    return {k.get("IDTRALOI") or k.get("idtraloi") for k in props.get("kqdg") or []}


def handle(env, props, cmds, state=None):
    state = {} if state is None else state
    now, user = props["current_timestamp"], props["auth"]["user"]
    evs = {e["id"]: e for e in events(props) if eligible(e, user)}
    done = registered_ids(props)
    for kind, *a in cmds:
        if kind == "ds":
            notify(env, *listing(props))
            continue
        if kind == "dadk":
            notify(env, *dadk_listing(props))
            continue
        if kind == "thoi":
            notify(env, "Ok, giữ nguyên đăng ký.")
            continue
        eid, idx = a
        e = evs.get(eid)
        if not e:
            notify(env, f"Không thấy sự kiện mã {eid} nào hợp với khoa/khóa của sếp.")
            continue
        if kind == "theo":
            if is_open(e, now):
                notify(env, f"{e['title']}\nSự kiện này đã mở đăng ký rồi, đăng ký luôn nhé.", reg_rows(e) if e["opts"] else None)
            elif not e["ok"] or not e["bd"] or e["bd"] <= now:
                notify(env, f"{e['title']}\nSự kiện này không còn lịch mở đăng ký để theo dõi.")
            else:
                if eid not in state.setdefault("watch", []):
                    state["watch"].append(eid)
                notify(env, f"🔔 Đã theo dõi: {e['title']}\nMở đăng ký lúc {fmt(e['bd'])}, tới giờ em báo kèm nút đăng ký.")
            continue
        if kind in ("huy", "huyok"):  # trang chi cho huy luc cong dang ky con mo
            o = e["opts"][idx - 1] if idx and 1 <= idx <= len(e["opts"]) else None
            if not o or o["id"] not in done:
                notify(env, f"{e['title']}\nSếp chưa đăng ký lựa chọn này (hoặc đã hủy rồi).")
            elif not is_open(e, now):
                notify(env, f"{e['title']}\n🔒 Đã hết hạn hủy (cổng đăng ký đã đóng).")
            elif kind == "huy":
                notify(env, f"Hủy đăng ký?\n{e['title']} ({o['ten']}, +{o['diem']}đ)",
                       [[("✅ Có, hủy", f"huyok:{eid}:{idx}"), ("↩️ Thôi", "thoi")]])
            else:
                try:
                    p = post_dk(env, e, o, huy=True)
                except Exception as ex:
                    notify(env, f"❌ Hủy lỗi: {ex!r}\n{e['title']}")
                    continue
                fl = p.get("flash") or {}
                gone = o["id"] not in registered_ids(p)
                notify(env, ("✅ Đã hủy" if gone else "❌ Chưa hủy được") + f": {e['title']} ({o['ten']})\n"
                       + str(fl.get("success") or fl.get("error") or ""))
                if gone:
                    done.discard(o["id"])
            continue
        if not is_open(e, now):
            notify(env, f"{e['title']}\nSự kiện chưa mở hoặc đã đóng đăng ký.")
            continue
        if kind == "pick":
            notify(env, f"{e['title']}\nChọn một lựa chọn để đăng ký:", pick_rows(e))
            continue
        o, err = choose(e, idx, done)
        if err:
            notify(env, f"{e['title']}\n{err}")
            continue
        try:
            p = post_dk(env, e, o)
        except Exception as ex:  # khong tu thu lai; canh slot la viec khac
            notify(env, f"❌ Đăng ký lỗi: {ex!r}\n{e['title']}")
            continue
        fl = p.get("flash") or {}
        ok = o["id"] in registered_ids(p)
        notify(env, ("✅ Đã đăng ký" if ok else "❌ Chưa đăng ký được") + f": {e['title']} ({o['ten']})\n"
               + str(fl.get("success") or fl.get("error") or ""))


def main():
    env = load_env()
    if "--kb" in sys.argv:  # gui 1 lan: ban phim duoi o chat Telegram (2 nut), roi thoat
        kb = {"keyboard": [["📋 Danh sách sự kiện", "✅ Sự kiện đã đăng ký"]], "resize_keyboard": True}
        tg_call(env, "sendMessage", chat_id=env["TG_CHAT_ID"], text="Đã cập nhật nút bên dưới.", reply_markup=json.dumps(kb))
        return
    once = "--once" in sys.argv
    cli = []
    if "--dk" in sys.argv:
        c = parse_cmd(" ".join(["dk"] + sys.argv[sys.argv.index("--dk") + 1:][:2]))
        c or sys.exit("--dk can ma so su kien, vi du: --dk 107")
        cli = [c]  # ("dk", ma, so)
    interval = max(30, int(env.get("INTERVAL", 60)))  # khong cho hoi day hon 30s
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    while True:
        try:
            props = fetch_props(env)
            handle(env, props, cli or tg_commands(env, state), state)  # --dk la thu tay: khong doc Telegram
            cli = []
            for text, rows in diff(props, state):
                notify(env, text, rows)
            state["logged_out"] = False
        except NoLogin as e:
            if not state.get("logged_out"):  # chi bao 1 lan, tranh spam
                notify(env, f"HET PHIEN DANG NHAP ({e}). Dang nhap lai roi dan Cookie moi vao .env, chay lai script.")
                state["logged_out"] = True
        except Exception as e:  # ponytail: loi mang chi in log, khong bao Telegram; them dem loi lien tiep neu can
            print("loi:", repr(e), flush=True)
        STATE.write_text(json.dumps(state), encoding="utf-8")
        if once:
            return
        time.sleep(interval * random.uniform(0.8, 1.2))


def selftest():
    def ev(i, bd, kt, khoa="", gh="0", ok=1):
        return {"ID": i, "CAUHOI": f"<b>SK{i}</b>", "DIEMMAX": 3, "THOIGIANBDDKY": bd, "THOIGIANKTDKY": kt,
                "DADUYET": ok, "MAKHOA": khoa or None, "SVKHOADCDKY": gh, "DOITUONG_KHOAHOC": "2024,2025",
                "DIADIEM": "HT", "NGAYBDSK": 1797613200, "NGAYKTSK": 1797613200, "THOIGIANBD": "8 giờ 30",
                "TRALOI": {"1": {"ID": 9, "NOIDUNG": "Tham gia", "DIEM": 3, "HT_TRENTKB": 1, "DADUYET": 1, "SOLUONGMAX": 250},
                           "2": {"ID": 10, "NOIDUNG": "Ban tổ chức", "DIEM": 5, "HT_TRENTKB": 0, "DADUYET": 1, "SOLUONGMAX": -1}}}

    def props(now, cs):
        return {"current_timestamp": now, "auth": {"user": {"madv": "QT", "khoahoc": "2024"}},
                "bdg": {"3": {"STTDIEU": 3, "NHOM_CAUHOI": {"1": {"CAUHOI": {str(c["ID"]): c for c in cs}}}}}}

    st = {}
    D = lambda *x: [t for t, _ in diff(*x)]  # chi lay phan chu cua tin
    a, b = ev(1, 100, 200), ev(2, 100, 200, khoa="KT", gh="1")  # b: chi danh cho khoa KT -> bo
    m = D(props(150, [a, b]), st)
    assert len(m) == 1 and "1 sự kiện" in m[0] and "1 đang mở" in m[0], m
    assert D(props(160, [a, b]), st) == []  # khong doi -> im lang
    c = ev(3, 300, 400)
    m = D(props(250, [a, b, c]), st)
    assert len(m) == 1 and "SỰ KIỆN MỚI" in m[0] and "SK3" in m[0] and "<b>" not in m[0], m
    # noi dung tin: ngay to chuc (gio VN, khong lech theo may), diem, chi hien lua chon dang ky duoc
    assert "Tổ chức: 19/12 (8 giờ 30)" in m[0] and "+5đ" not in m[0], m  # +5 la lua chon an "Ban to chuc"
    assert "\nĐiều 3 · +3đ\n" in m[0], m
    assert "khoa QT, khóa 2024" in m[0], m  # user gia lap trong props() la khoa QT
    assert fmt(1796058000) == "01/12 00:00"
    assert D(props(350, [a, c]), copy_st := json.loads(json.dumps(st))) == []  # c mo cong nhung sep KHONG theo doi -> im
    st["watch"] = [3]                                                        # sep da bam "Theo doi" c
    m = D(props(350, [a, c]), st)
    assert len(m) == 1 and "MỞ CỔNG" in m[0] and "SK3" in m[0] and st["watch"] == [], m
    assert D(props(360, [a, c]), st) == []

    # --- buoc B: lenh Telegram, nut bam, dang ky (post_dk va notify bi thay, khong goi mang) ---
    assert parse_cmd("dk 107") == ("dk", 107, None) and parse_cmd("/DK 5945 2") == ("dk", 5945, 2)
    assert parse_cmd("dk:5945:2") == ("dk", 5945, 2) and parse_cmd("pick:5945") == ("pick", 5945, None)
    assert parse_cmd("ds") == ("ds",) and parse_cmd("/sk") == ("ds",) and parse_cmd("📋 Danh sách sự kiện") == ("ds",)
    assert parse_cmd("hi") is None and parse_cmd("dk abc") is None and parse_cmd("ds 3") is None
    assert merge_cookies("a=1; b=2", ["b=9; path=/", "XSRF-TOKEN=x%3D; secure"]) == "a=1; b=9; XSRF-TOKEN=x%3D"
    p = props(150, [a, b])
    e1 = next(e for e in events(p) if e["id"] == 1)
    assert choose(e1, None, set())[0]["id"] == 9 and "đã đăng ký" in choose(e1, None, {9})[1]
    assert "không hợp lệ" in choose(e1, 5, set())[1]
    # nut bam: 1 lua chon -> dang ky luon; nhieu -> nut chon; chi hien khi dang mo va chua dang ky
    assert reg_rows(e1) == [[("✅ Đăng ký +3đ", "dk:1")]]
    multi = dict(e1, opts=e1["opts"] + [{"id": 11, "ten": "Buổi 2", "diem": 3, "max": 5}])
    assert reg_rows(multi)[0][0][1] == "pick:1" and pick_rows(multi)[0][1][1] == "dk:1:2"
    s2 = {}
    diff(props(150, [a]), s2)
    ((_, rows),) = diff(props(250, [a, c]), s2)  # c moi nhung chua mo (bd=300) -> nut Theo doi, khong nut Dang ky
    assert rows == [[("🔔 Theo dõi lịch đăng ký", "theo:3")]], rows
    s2["watch"] = [3]
    ((_, rows),) = diff(props(350, [a, c]), s2)  # c mo cong -> co nut
    assert rows == [[("✅ Đăng ký +3đ", "dk:3")]], rows
    text, rows = listing(props(350, [a, c]))  # a da qua han -> khong hien
    assert "Mã 3" in text and "(8 giờ 30) · HT\nĐăng ký" in text and "đang mở" in text and "Mã 1" not in text, text  # co dia diem
    assert rows == [[("✅ Đăng ký +3đ · SK3", "dk:3")]], rows
    reg = props(150, [a]) | {"kqdg": [{"IDTRALOI": 9}]}  # da dang ky -> bao "da dang ky", khong nut
    text, rows = listing(reg)
    assert "đã đăng ký" in text and not rows, text
    # handle: notify va post_dk bi thay
    sent, posted, g = [], [], globals()
    old = (g["notify"], g["post_dk"])
    g["notify"] = lambda env, t, rows=None: sent.append((t, rows))
    g["post_dk"] = lambda env, e, o: posted.append((e["id"], o["id"], o["diem"])) or {"flash": {"success": "ok"}, "kqdg": [{"IDTRALOI": o["id"]}]}
    try:
        handle({}, p, [("dk", 1, None)])                           # dang mo, hop khoa -> dang ky
        handle({}, p, [("dk", 3, None), ("dk", 2, None)])          # khong co / khoa khac (KT) -> KHONG dang ky
        handle({}, props(500, [a]), [("dk", 1, None)])             # qua han -> KHONG dang ky
        handle({}, p, [("ds",), ("pick", 1, None)])                # liet ke + mo danh sach chon
    finally:
        g["notify"], g["post_dk"] = old
    assert posted == [(1, 9, 3)], posted
    assert sent[0][0].startswith("✅") and "Không thấy" in sent[1][0] and "Không thấy" in sent[2][0] and "đã đóng" in sent[3][0], sent
    assert "Mã 1" in sent[4][0] and sent[5][1] == [[("Tham gia (+3đ)", "dk:1:1")]], sent

    # --- huy dang ky (post_dk bi thay, KHONG goi mang) ---
    assert parse_cmd("dadk") == ("dadk",) and parse_cmd("✅ Sự kiện đã đăng ký") == ("dadk",) and parse_cmd("thoi") == ("thoi",)
    assert parse_cmd("huy:5945:1") == ("huy", 5945, 1) and parse_cmd("huyok:7:2") == ("huyok", 7, 2) and parse_cmd("huy") is None
    text, rows = dadk_listing(props(350, [a, c]))  # chua dang ky gi
    assert "chưa đăng ký" in text and not rows, text
    r = props(150, [a]) | {"kqdg": [{"IDTRALOI": 9}]}  # a dang mo (100-200) + da dang ky -> co nut Huy
    text, rows = dadk_listing(r)
    assert "còn hủy được" in text and "Mã 1" in text and rows == [[("❌ Hủy · SK1", "huy:1:1")]], (text, rows)
    text, rows = dadk_listing(props(250, [a]) | {"kqdg": [{"IDTRALOI": 9}]})  # qua han dang ky -> khong nut
    assert "hết hạn hủy" in text and not rows, (text, rows)
    sent, posted = [], []
    g["notify"] = lambda env, t, rows=None: sent.append((t, rows))
    g["post_dk"] = lambda env, e, o, huy=False: posted.append((e["id"], o["id"], huy)) or {"flash": {"success": "ok"}, "kqdg": []}
    try:
        handle({}, r, [("huy", 1, 1)])                                       # moi hoi xac nhan, CHUA huy
        handle({}, r, [("thoi",)])
        handle({}, p, [("huyok", 1, 1)])                                     # p: chua dang ky -> KHONG huy
        handle({}, props(250, [a]) | {"kqdg": [{"IDTRALOI": 9}]}, [("huyok", 1, 1)])  # qua han -> KHONG huy
        assert posted == [], posted
        handle({}, r, [("huyok", 1, 1)])                                     # xac nhan -> huy that (gia)
    finally:
        g["notify"], g["post_dk"] = old
    assert posted == [(1, 9, True)], posted
    assert sent[0][1] == [[("✅ Có, hủy", "huyok:1:1"), ("↩️ Thôi", "thoi")]] and "giữ nguyên" in sent[1][0], sent
    assert "chưa đăng ký" in sent[2][0] and "hết hạn hủy" in sent[3][0] and sent[4][0].startswith("✅ Đã hủy"), sent
    # --- theo doi lich dang ky ---
    assert parse_cmd("theo:3") == ("theo", 3, None) and parse_cmd("theo") is None
    sent, ws = [], {}
    g["notify"] = lambda env, t, rows=None: sent.append((t, rows))
    try:
        pp = props(150, [a, c])  # a dang mo (100-200), c chua mo (300)
        handle({}, pp, [("theo", 3, None), ("theo", 3, None)], ws)   # bam 2 lan -> chi 1 muc
        handle({}, pp, [("theo", 1, None), ("theo", 9, None)], ws)   # 1: da mo -> nut Dang ky; 9: khong co
    finally:
        g["notify"] = old[0]
    assert ws["watch"] == [3], ws
    assert "Đã theo dõi" in sent[0][0] and "đã mở đăng ký" in sent[2][0] and sent[2][1] == [[("✅ Đăng ký +3đ", "dk:1")]], sent
    assert "Không thấy" in sent[3][0], sent
    print("selftest OK")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
