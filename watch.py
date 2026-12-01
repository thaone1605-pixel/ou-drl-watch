"""Canh su kien DRL OU, bao Telegram. Chi dung thu vien chuan.
Chay:  python watch.py            (lap mai)
       python watch.py --once     (kiem 1 lan roi thoat)
       python watch.py --selftest (tu kiem logic, khong goi mang)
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


def fetch_props(env):
    req = urllib.request.Request(
        env.get("BASE", BASE) + "/diemrl/dangkysukien",
        headers={"Cookie": env["COOKIE"], "User-Agent": "Mozilla/5.0", "Accept": "text/html"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            final, html = r.geturl(), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 419):
            raise NoLogin(str(e.code))
        raise
    m = re.search(r'<script[^>]*data-page="app"[^>]*>(.*?)</script>', html, re.S)
    if "/login" in final or not m:
        raise NoLogin("bi day ve trang login")
    return json.loads(m.group(1))["props"]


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
                    "dieu": dieu.get("STTDIEU"),                    "diem": c.get("DIEMMAX"),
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


def main():
    env = load_env()
    once = "--once" in sys.argv
    interval = max(30, int(env.get("INTERVAL", 60)))  # khong cho hoi day hon 30s
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    while True:
        try:
            for m in diff(fetch_props(env), state):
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
    print("selftest OK")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
