#!/usr/bin/env python3
"""Tăng follow TikTok tự động cho @nh4nz (Single-Shot + Đồng bộ UA & Client Hints)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
import sys
import time

import requests
from requests.adapters import HTTPAdapter

BASE = "https://tikfollowers.com"
LANDING = "/free-tiktok-followers"
STATE_FILE = "tik_state.json"

DEFAULT_USER = "nh4nz"
KNOWN_UIDS = {
    "nh4nz": "7053130712026711041",
}

# Danh sách hồ sơ thiết bị đồng bộ (User-Agent + Client Hints)
DEVICE_PROFILES = [
    # Android (Chrome)
    {
        "ua": "Mozilla/5.0 (Linux; Android 14; SM-S928B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Mobile Safari/537.36",
        "mobile": "?1",
        "platform": '"Android"',
        "ch_ua": '"Chromium";v="134", "Not:A-Brand";v="24", "Google Chrome";v="134"',
    },
    {
        "ua": "Mozilla/5.0 (Linux; Android 13; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Mobile Safari/537.36",
        "mobile": "?1",
        "platform": '"Android"',
        "ch_ua": '"Chromium";v="133", "Not:A-Brand";v="24", "Google Chrome";v="133"',
    },
    {
        "ua": "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Mobile Safari/537.36",
        "mobile": "?1",
        "platform": '"Android"',
        "ch_ua": '"Chromium";v="134", "Not:A-Brand";v="24", "Google Chrome";v="134"',
    },
    {
        "ua": "Mozilla/5.0 (Linux; Android 13; Redmi Note 12 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Mobile Safari/537.36",
        "mobile": "?1",
        "platform": '"Android"',
        "ch_ua": '"Chromium";v="132", "Not:A-Brand";v="24", "Google Chrome";v="132"',
    },
    {
        "ua": "Mozilla/5.0 (Linux; Android 14; CPH2581) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Mobile Safari/537.36",
        "mobile": "?1",
        "platform": '"Android"',
        "ch_ua": '"Chromium";v="133", "Not:A-Brand";v="24", "Google Chrome";v="133"',
    },
    # iPhone (Safari & Chrome - Safari không gửi sec-ch-ua mặc định)
    {
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1",
        "mobile": None,
        "platform": None,
        "ch_ua": None,
    },
    {
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_6_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Mobile/15E148 Safari/604.1",
        "mobile": None,
        "platform": None,
        "ch_ua": None,
    },
    {
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/134.0.6998.33 Mobile/15E148 Safari/604.1",
        "mobile": None,
        "platform": None,
        "ch_ua": None,
    },
    # Windows & macOS (Chrome / Edge)
    {
        "ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
        "mobile": "?0",
        "platform": '"Windows"',
        "ch_ua": '"Chromium";v="134", "Not:A-Brand";v="24", "Google Chrome";v="134"',
    },
    {
        "ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36 Edg/133.0.0.0",
        "mobile": "?0",
        "platform": '"Windows"',
        "ch_ua": '"Chromium";v="133", "Not:A-Brand";v="24", "Microsoft Edge";v="133"',
    },
    {
        "ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
        "mobile": "?0",
        "platform": '"macOS"',
        "ch_ua": '"Chromium";v="134", "Not:A-Brand";v="24", "Google Chrome";v="134"',
    },
    {
        "ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7_2) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15",
        "mobile": None,
        "platform": None,
        "ch_ua": None,
    },
]

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

def say(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)

def clean_name(v: str) -> str:
    v = re.sub(r"^https?://(www\.|m\.)?tiktok\.com/@?", "", (v or "").strip(), flags=re.I)
    return v.split("?")[0].split("/")[0].lstrip("@").strip()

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

class Tik:
    def __init__(self, base=BASE, proxy: str | None = None, timeout=30):
        self.base, self.timeout = base.rstrip("/"), timeout
        self.proxy = proxy
        self.s = requests.Session()
        if self.proxy:
            self.s.proxies.update({"http": self.proxy, "https": self.proxy})

        profile = random.choice(DEVICE_PROFILES)
        headers = {
            "user-agent": profile["ua"],
            "accept": "application/json, text/plain, */*",
            "accept-language": "vi-VN,vi;q=0.9,en;q=0.8",
            "content-type": "application/json",
            "x-requested-with": "XMLHttpRequest",
            "origin": self.base,
            "referer": self.base + LANDING,
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",
        }
        if profile["ch_ua"]:
            headers["sec-ch-ua"] = profile["ch_ua"]
            headers["sec-ch-ua-mobile"] = profile["mobile"]
            headers["sec-ch-ua-platform"] = profile["platform"]

        self.s.headers.update(headers)
        ad = HTTPAdapter(pool_connections=2, pool_maxsize=2, max_retries=0)
        self.s.mount("https://", ad)
        self.s.mount("http://", ad)

    def get_token(self) -> str:
        for i in range(3):
            try:
                r = self.s.get(f"{self.base}/api/token", params={"scope": "tools"}, timeout=self.timeout)
                r.raise_for_status()
                return r.json()["token"]
            except (requests.RequestException, KeyError, ValueError) as e:
                if i == 2:
                    raise RuntimeError(f"Không lấy được token: {e}") from e
                time.sleep(2 + i * 2)
        raise RuntimeError("Không lấy được token")

    def send_once(self, username: str, amount: int = 0) -> dict:
        uname = clean_name(username)
        payload = {"type": "followers", "username": uname}
        if uname.lower() in KNOWN_UIDS:
            payload["user_id"] = KNOWN_UIDS[uname.lower()]
        if amount:
            payload["amount"] = amount

        for i in range(2):
            tok = self.get_token()
            try:
                r = self.s.post(
                    f"{self.base}/api/process",
                    json=payload,
                    headers={"x-request-token": tok},
                    timeout=self.timeout,
                )
            except requests.RequestException as e:
                if i == 1:
                    raise RuntimeError(f"Lỗi mạng: {e}") from e
                time.sleep(3)
                continue

            try:
                body = r.json() if r.text else None
            except ValueError:
                body = None

            if r.ok:
                return body or {}

            err = ApiError(r.status_code, body, r.text)
            if err.token_bad and i == 0:
                continue
            raise err
        raise RuntimeError("Gửi request thất bại")

FIELDS = ("username", "requests_ok", "delivered", "rounds", "last_run", "note")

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

def main() -> int:
    ap = argparse.ArgumentParser(description="Tăng follow TikTok (1 lượt/lần chạy).")
    ap.add_argument("-u", "--user", default=DEFAULT_USER, help="username TikTok")
    ap.add_argument("-a", "--amount", type=int, default=0, help="số follow mỗi lần")
    ap.add_argument("--proxy", default=None, help="proxy nếu có")
    opts = ap.parse_args()

    name = clean_name(opts.user)
    saved = load_state().get(name.lower(), {})
    task = {
        "username": name,
        "delivered": int(saved.get("delivered") or 0),
        "requests_ok": int(saved.get("requests_ok") or 0),
        "rounds": int(saved.get("rounds") or 0) + 1,
        "last_run": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": "",
    }

    cli = Tik(proxy=opts.proxy)
    say(f"▶ Chạy lượt #{task['rounds']} cho @{name}...")

    try:
        resp = cli.send_once(name, opts.amount)
    except ApiError as e:
        if e.daily:
            task["note"] = "Hết lượt ngày"
            say(f"⛔ Hết lượt miễn phí hôm nay ({e.message}) → Thoát chờ đợt sau.")
            save_state(task)
            return 0
        if e.cooldown:
            task["note"] = "Đang cooldown"
            say(f"⏳ Chưa hết thời gian chờ ({e.message}) → Thoát chờ đợt sau.")
            save_state(task)
            return 0
        if e.not_found:
            task["note"] = "Không tìm thấy user"
            say(f"❌ Không tìm thấy @{name}.")
            save_state(task)
            return 1
        task["note"] = f"Lỗi {e.status}: {e.message}"
        say(f"⚠️ Lỗi API: {e}")
        save_state(task)
        return 0
    except Exception as e:
        task["note"] = str(e)
        say(f"⚠️ Lỗi kết nối: {e}")
        save_state(task)
        return 0

    gave = (resp.get("delivery") or {}).get("amount")
    status = str(resp.get("status") or resp.get("outcome") or "ok").lower()
    task["requests_ok"] += 1
    task["note"] = "OK"

    if isinstance(gave, int) and gave > 0:
        task["delivered"] += gave
        say(f"✅ @{name} +{gave} follow · Tổng tích lũy: +{task['delivered']}")
    else:
        say(f"ℹ️ @{name} phản hồi: {status} · Tổng tích lũy: +{task['delivered']}")

    save_state(task)
    return 0


if __name__ == "__main__":
    sys.exit(main())
