"""Canh su kien DRL OU, bao Telegram. Chi dung thu vien chuan.
Chay:  python watch.py            (lap mai)
       python watch.py --once     (kiem 1 lan roi thoat)
       python watch.py --selftest (tu kiem logic, khong goi mang)
       python watch.py --once --dk 107 [so]  (DANG KY THAT 1 su kien, de thu tay)
Tren Telegram: nhan "dk <ma>" (hoac "dk <ma> <so>" neu su kien nhieu buoi) de bot dang ky giup.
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


def post_dk(env, e, o):
    """Gui lenh dang ky y nhu nut DANG KY tren trang (Inertia POST). Tra props trang sau khi gui."""
    cookie = merge_cookies(env["COOKIE"], get_page(env)[1])  # lay XSRF-TOKEN moi
    xsrf = urllib.parse.unquote(dict(p.strip().split("=", 1) for p in cookie.split(";"))["XSRF-TOKEN"])
    body = json.dumps({"iddieu": e["iddieu"], "idcauhoi": e["id"], "idtraloi": o["id"], "d": o["diem"]}).encode()
    req = urllib.request.Request(
        env.get("BASE", BASE) + "/diemrl/sv_dkthamgiask", body, method="POST",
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
            f"Dành cho: khoa {e['khoa'] or 'tất cả'}, khóa {kh} → hợp với sếp (khoa {user.get('madv')}, khóa {user.get('khoahoc')})\n"
            f"Muốn đăng ký: nhắn \"dk {e['id']}\"")


def diff(props, state):
    """So voi lan truoc, tra ve danh sach tin can gui. Lan dau chi gui tom tat."""
    now, user = props["current_timestamp"], props["auth"]["user"]
    evs = [e for e in events(props) if eligible(e, user)]
    first = "seen" not in state
    seen = state.setdefault("seen", {})
    msgs = []
    for e in evs:
        is_open = e["ok"] and e["bd"] and e["bd"] <= now <= (e["kt"] or 0)
        old = seen.get(str(e["id"]))
        if not first:
            if old is None:
                msgs.append(("🟢 SỰ KIỆN MỚI, ĐANG MỞ ĐĂNG KÝ" if is_open else "🆕 SỰ KIỆN MỚI") + "\n" + describe(e, user))
            elif is_open and not old["open"]:
                msgs.append("🟢 MỞ CỔNG ĐĂNG KÝ\n" + describe(e, user))
        seen[str(e["id"])] = {"open": bool(is_open)}
    if first:
        n_open = sum(v["open"] for v in seen.values())
        msgs.append(f"Bắt đầu canh: {len(evs)} sự kiện hợp khoa/khóa của sếp, {n_open} đang mở.")
    return msgs


def notify(env, text):
    print(datetime.now().strftime("%H:%M:%S"), text, flush=True)
    if env.get("TG_TOKEN"):
        data = urllib.parse.urlencode({"chat_id": env["TG_CHAT_ID"], "text": text}).encode()
        urllib.request.urlopen(f"https://api.telegram.org/bot{env['TG_TOKEN']}/sendMessage", data, timeout=20).read()


def parse_cmd(text):
    """'dk 107' / '/dk 107 2' -> (107, 2|None); khac -> None."""
    w = (text or "").strip().lstrip("/").lower().split()
    if len(w) >= 2 and w[0] == "dk" and w[1].isdigit():
        return int(w[1]), int(w[2]) if len(w) > 2 and w[2].isdigit() else None


def tg_commands(env, state):
    """Doc lenh tu Telegram. CHI nhan tin tu dung TG_CHAT_ID cua sep, nguoi la nhan bot cung bi bo qua."""
    if not env.get("TG_TOKEN"):
        return []
    data = urllib.parse.urlencode({"offset": state.get("tg_offset", 0), "timeout": 0}).encode()
    r = json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{env['TG_TOKEN']}/getUpdates", data, timeout=20))
    out = []
    for u in r["result"]:
        state["tg_offset"] = u["update_id"] + 1  # danh dau da doc truoc, loi thi KHONG tu thu lai (tranh dang ky lap)
        m = u.get("message") or {}
        c = parse_cmd(m.get("text"))
        if c and str((m.get("chat") or {}).get("id")) == str(env["TG_CHAT_ID"]):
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


def handle(env, props, cmds):
    now, user = props["current_timestamp"], props["auth"]["user"]
    evs = {e["id"]: e for e in events(props) if eligible(e, user)}
    done = registered_ids(props)
    for eid, idx in cmds:
        e = evs.get(eid)
        if not e:
            notify(env, f"Không thấy sự kiện mã {eid} nào hợp với khoa/khóa của sếp.")
            continue
        if not (e["ok"] and e["bd"] and e["bd"] <= now <= (e["kt"] or 0)):
            notify(env, f"{e['title']}\nSự kiện chưa mở hoặc đã đóng đăng ký.")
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
    once = "--once" in sys.argv
    cli = []
    if "--dk" in sys.argv:
        c = parse_cmd(" ".join(["dk"] + sys.argv[sys.argv.index("--dk") + 1:][:2]))
        c or sys.exit("--dk can ma so su kien, vi du: --dk 107")
        cli = [c]
    interval = max(30, int(env.get("INTERVAL", 60)))  # khong cho hoi day hon 30s
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    while True:
        try:
            props = fetch_props(env)
            handle(env, props, cli or tg_commands(env, state))  # --dk la thu tay: khong doc Telegram
            cli = []
            for m in diff(props, state):
                notify(env, m)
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
    a, b = ev(1, 100, 200), ev(2, 100, 200, khoa="KT", gh="1")  # b: chi danh cho khoa KT -> bo
    m = diff(props(150, [a, b]), st)
    assert len(m) == 1 and "1 sự kiện" in m[0] and "1 đang mở" in m[0], m
    assert diff(props(160, [a, b]), st) == []  # khong doi -> im lang
    c = ev(3, 300, 400)
    m = diff(props(250, [a, b, c]), st)
    assert len(m) == 1 and "SỰ KIỆN MỚI" in m[0] and "SK3" in m[0] and "<b>" not in m[0], m
    # noi dung tin: ngay to chuc (gio VN, khong lech theo may), diem, chi hien lua chon dang ky duoc
    assert "Tổ chức: 19/12 (8 giờ 30)" in m[0] and "+5đ" not in m[0], m  # +5 la lua chon an "Ban to chuc"
    assert "\nĐiều 3 · +3đ\n" in m[0], m
    assert "khoa QT, khóa 2024" in m[0], m  # user gia lap trong props() la khoa QT
    assert fmt(1796058000) == "01/12 00:00"
    m = diff(props(350, [a, c]), st)
    assert len(m) == 1 and "MỞ CỔNG" in m[0] and "SK3" in m[0], m
    assert diff(props(360, [a, c]), st) == []

    # --- buoc B: lenh Telegram + dang ky (post_dk va notify bi thay, khong goi mang) ---
    assert parse_cmd("dk 107") == (107, None) and parse_cmd("/DK 5945 2") == (5945, 2)
    assert parse_cmd("hi") is None and parse_cmd("dk abc") is None
    assert merge_cookies("a=1; b=2", ["b=9; path=/", "XSRF-TOKEN=x%3D; secure"]) == "a=1; b=9; XSRF-TOKEN=x%3D"
    p = props(150, [a, b])
    e1 = next(e for e in events(p) if e["id"] == 1)
    assert choose(e1, None, set())[0]["id"] == 9 and "đã đăng ký" in choose(e1, None, {9})[1]
    assert "không hợp lệ" in choose(e1, 5, set())[1]
    sent, posted, g = [], [], globals()
    old = (g["notify"], g["post_dk"])
    g["notify"] = lambda env, t: sent.append(t)
    g["post_dk"] = lambda env, e, o: posted.append((e["id"], o["id"], o["diem"])) or {"flash": {"success": "ok"}, "kqdg": [{"IDTRALOI": o["id"]}]}
    try:
        handle({}, p, [(1, None)])                # dang mo, hop khoa -> dang ky
        handle({}, p, [(3, None), (2, None)])     # khong co / khoa khac (KT) -> KHONG dang ky
        handle({}, props(500, [a]), [(1, None)])  # qua han -> KHONG dang ky
    finally:
        g["notify"], g["post_dk"] = old
    assert posted == [(1, 9, 3)], posted
    assert sent[0].startswith("✅") and "Không thấy" in sent[1] and "Không thấy" in sent[2] and "đã đóng" in sent[3], sent
    print("selftest OK")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
