#!/usr/bin/env python3
"""Tăng follow TikTok tự động cho @nh4nz (Tối ưu 1 luồng, tự làm mới phiên)."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import random
import re
import sys
import threading
import time

try:
    import requests
    from requests.adapters import HTTPAdapter
except ImportError:
    os.system(f"{sys.executable} -m pip install -q requests")
    import requests
    from requests.adapters import HTTPAdapter

BASE = "https://tikfollowers.com"
LANDING = "/free-tiktok-followers"
STATE_FILE = "tik_state.json"

DEFAULT_USER = "nh4nz"
KNOWN_UIDS = {
    "nh4nz": "7053130712026711041",
}

USER_AGENTS = [
    "Mozilla/5.0 (Linux; Android 13; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

STOP = threading.Event()


def say(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def clock(epoch: float) -> str:
    return dt.datetime.fromtimestamp(epoch).strftime("%H:%M:%S")


def human(sec: float) -> str:
    sec = int(max(0, sec))
    if sec >= 3600:
        return f"{sec // 3600}h{sec % 3600 // 60:02d}m"
    return f"{sec // 60}m{sec % 60:02d}s" if sec >= 60 else f"{sec}s"


def clean_name(v: str) -> str:
    v = re.sub(r"^https?://(www\.|m\.)?tiktok\.com/@?", "", (v or "").strip(), flags=re.I)
    return v.split("?")[0].split("/")[0].lstrip("@").strip()


def as_epoch(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            v = float(s)
        except ValueError:
            try:
                return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return None
    if isinstance(v, (int, float)):
        v = float(v)
        return v / 1000 if v > 1e12 else v if v > 1e9 else time.time() + v
    return None


def next_midnight() -> float:
    d = dt.datetime.now().date() + dt.timedelta(days=1)
    return dt.datetime.combine(d, dt.time(0, 10)).timestamp()


def sleep_until(epoch: float) -> None:
    while not STOP.is_set() and epoch > time.time():
        STOP.wait(min(epoch - time.time(), 5))


class ApiError(Exception):
    def __init__(self, status: int, body: dict | None, text: str = ""):
        self.status, self.body = status, body or {}
        self.code = str(self.body.get("code") or "")
        self.message = str(self.body.get("message") or text[:200] or f"HTTP {status}")
        super().__init__(f"HTTP {status} {self.code} {self.message}")

    cooldown = property(lambda s: s.code in ("cooldown", "rate_limited", "too_many_requests") or s.status == 429)
    daily = property(lambda s: bool(s.body.get("daily_limit")))
    token_bad = property(lambda s: s.code in ("token_missing", "token_invalid", "token_expired") or s.status == 401)
    not_found = property(lambda s: s.code in ("not_found", "user_not_found") or s.status == 404)
    wake_at = property(lambda s: as_epoch(s.body.get("retry_at") or s.body.get("next_at")))


class Tik:
    def __init__(self, base=BASE, proxy: str | None = None, timeout=45):
        self.base, self.timeout = base.rstrip("/"), timeout
        self.proxy = proxy
        self.requests_made = 0
        self.reset_session()

    def reset_session(self) -> None:
        self.s = requests.Session()
        if self.proxy:
            self.s.proxies.update({"http": self.proxy, "https": self.proxy})
        self.s.headers.update({
            "user-agent": random.choice(USER_AGENTS),
            "accept": "application/json, text/plain, */*",
            "accept-language": "vi-VN,vi;q=0.9,en;q=0.8",
            "content-type": "application/json",
            "x-requested-with": "XMLHttpRequest",
            "origin": self.base,
            "referer": self.base + LANDING,
        })
        ad = HTTPAdapter(pool_connections=4, pool_maxsize=4, max_retries=0)
        self.s.mount("https://", ad)
        self.s.mount("http://", ad)
        self._tok, self._deadline = None, 0.0

    def token(self, force_new: bool = False) -> str:
        if not force_new and self._tok and time.time() < self._deadline:
            return self._tok
        for i in range(4):
            try:
                r = self.s.get(f"{self.base}/api/token", params={"scope": "tools"}, timeout=self.timeout)
                r.raise_for_status()
                d = r.json()
                self._tok = d["token"]
                self._deadline = time.time() + max(30.0, float(d.get("expires_in") or 1800) - 60)
                return self._tok
            except (requests.RequestException, KeyError, ValueError) as e:
                if i == 3:
                    raise RuntimeError(f"Không lấy được token: {e}") from e
                time.sleep(2 + i * 3)
        raise RuntimeError("Không lấy được token")

    def send(self, username: str, amount: int = 0, retries: int = 3) -> dict:
        uname = clean_name(username)
        payload = {"type": "followers", "username": uname}
        if uname.lower() in KNOWN_UIDS:
            payload["user_id"] = KNOWN_UIDS[uname.lower()]
        if amount:
            payload["amount"] = amount

        for i in range(retries + 1):
            tok = self.token()
            try:
                r = self.s.post(
                    self.base + "/api/process",
                    json=payload,
                    headers={"x-request-token": tok},
                    timeout=self.timeout,
                )
                self.requests_made += 1
            except requests.RequestException as e:
                if i == retries:
                    raise RuntimeError(f"Lỗi mạng: {e}") from e
                time.sleep(2 * (i + 1))
                continue

            try:
                body = r.json() if r.text else None
            except ValueError:
                body = None

            if r.ok:
                return body or {}

            err = ApiError(r.status_code, body, r.text)
            if err.token_bad and i < retries:
                self.token(force_new=True)
                continue
            if r.status_code >= 500 and not err.cooldown and i < retries:
                time.sleep(3 * (i + 1))
                continue
            raise err
        raise RuntimeError("Gửi request thất bại")


FIELDS = ("username", "requests_ok", "delivered", "rounds", "note")


def load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(task: dict) -> None:
    data = {task["username"].lower(): {f: task[f] for f in FIELDS}}
    try:
        with open(STATE_FILE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(STATE_FILE + ".tmp", STATE_FILE)
    except Exception:
        pass


def run(cli: Tik, opts) -> dict:
    name = clean_name(opts.user)
    saved = load_state().get(name.lower(), {})
    task = {
        "username": name,
        "delivered": int(saved.get("delivered") or 0),
        "requests_ok": int(saved.get("requests_ok") or 0),
        "rounds": int(saved.get("rounds") or 0),
        "note": "",
        "tries": 0,
    }

    try:
        while not STOP.is_set():
            task["rounds"] += 1
            say(f"▶ Đang gửi yêu cầu follow → @{name} (lần {task['rounds']})...")
            try:
                resp = cli.send(name, opts.amount)
            except ApiError as e:
                task["rounds"] -= 1
                if e.daily:
                    wake = next_midnight()
                    task["note"] = f"Hết lượt ngày (daily_limit={e.body.get('daily_limit')})"
                    say(f"⛔ Hết lượt miễn phí hôm nay: {e.message} → Nghỉ tới {clock(wake)}")
                    save_state(task)
                    sleep_until(wake)
                    cli.reset_session()
                    continue

                if e.cooldown:
                    wake = (e.wake_at or time.time() + opts.cooldown) + random.uniform(3, 8)
                    say(f"⏳ Server yêu cầu chờ {human(wake - time.time())} → Chạy tiếp lúc {clock(wake)}")
                    save_state(task)
                    sleep_until(wake)
                    cli.reset_session()
                    continue

                if e.not_found:
                    task["note"] = "Không tìm thấy tài khoản"
                    say(f"❌ @{name}: Máy chủ không tìm thấy tài khoản. Dừng tool.")
                    break

                task["note"] = f"{e.status} {e.code}"
                say(f"❌ @{name}: Lỗi {e.status} ({e.code or '-'}) {e.message} → Thử lại sau 30s")
                sleep_until(time.time() + 30)
                continue

            except Exception as e:
                task["rounds"] -= 1
                task["tries"] += 1
                task["note"] = str(e)
                wait_sec = min(120, 15 * task["tries"])
                say(f"❌ @{name}: {e} → Thử lại sau {wait_sec}s")
                sleep_until(time.time() + wait_sec)
                continue

            gave = (resp.get("delivery") or {}).get("amount")
            status = str(resp.get("status") or resp.get("outcome") or "ok").lower()
            task["requests_ok"] += 1
            task["tries"], task["note"] = 0, ""

            if isinstance(gave, int) and gave > 0:
                task["delivered"] += gave
                say(f"✅ @{name} +{gave} follow · Tổng đã tăng: +{task['delivered']}")
            else:
                say(f"ℹ️ @{name} phản hồi: {status} · Tổng đã tăng: +{task['delivered']}")

            save_state(task)
            nxt = as_epoch(resp.get("next_at"))
            wake = (nxt if nxt and nxt > time.time() else time.time() + opts.cooldown) + random.uniform(5, 15)
            say(f"😴 Nghỉ {human(wake - time.time())} → Đợt tiếp theo lúc {clock(wake)}")
            sleep_until(wake)
            cli.reset_session()

    except KeyboardInterrupt:
        STOP.set()
        say("⏹ Đã dừng thủ công — đang lưu kết quả...")

    save_state(task)
    return task


def report(task: dict) -> None:
    path = f"ket_qua_{task['username']}_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    try:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerow(task)
    except OSError as e:
        say(f"Không ghi được file {path}: {e}")

    print(f"\n{'@acc':<26}{'lần':>6}{'tăng':>10}\n{'─' * 42}")
    print(f"@{task['username'][:24]:<25}{task['requests_ok']:>6}{task['delivered']:>+10}")
    print(f"{'─' * 42}\n📈 Tổng tăng: {task['delivered']:+,} follow · 💾 {path}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Tăng follow TikTok tự động cho 1 tài khoản.")
    ap.add_argument("-u", "--user", default=DEFAULT_USER, help=f"username TikTok (mặc định: {DEFAULT_USER})")
    ap.add_argument("-a", "--amount", type=int, default=0, help="số follow mỗi lần (0 = server tự chọn)")
    ap.add_argument("--cooldown", type=float, default=900, help="nghỉ mặc định (giây) nếu server không trả giờ")
    ap.add_argument("--proxy", default=None, help="proxy dạng http://user:pass@ip:port (nếu có)")
    opts = ap.parse_args()

    cli = Tik(proxy=opts.proxy)
    say(f"🔑 Đang lấy token khởi động cho @{opts.user}...")
    try:
        cli.token()
    except RuntimeError as e:
        say(f"❌ {e}")
        return 1

    say(f"✅ Sẵn sàng · Mục tiêu: @{opts.user} (UID: {KNOWN_UIDS.get(opts.user.lower(), 'N/A')}) · Nhấn Ctrl+C để dừng")
    task = run(cli, opts)
    report(task)
    print(f"🔧 Tổng request đã gửi: {cli.requests_made}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
