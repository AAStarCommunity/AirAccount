#!/usr/bin/env python3
"""只读巡检:守住 aastar.io Passkey 的信任边界。

由 systemd timer 每 30 分钟触发(见同目录 passkey-trust-check.{service,timer})。
只读,不改任何配置。检查三件事:

1. 授权文件 https://aastar.io/.well-known/webauthn 可访问,且名单与预期完全一致。
   名单里多一个域名 = 那个网站能调起用户所有 aastar.io Passkey。
2. 运行中的 kms-api 进程的实际环境变量:
   - KMS_ALLOW_LEGACY_PASSKEY 不能是 1(旧签名方式不检查来源);
   - KMS_ORIGIN 里不能有 rpId 域之外的来源。
3. 域名 aastar.io:到期日、防转移锁、NS 记录。

同一组异常连续出现两次才告警(防网络抖动),之后每 12 小时重发一次。
告警走 /etc/node-healthcheck.env 里的 TG_TOKEN / TG_CHAT(与 node-healthcheck 共用)。
只用标准库:板子上没有 jq / dig / whois。
"""
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

DOMAIN = os.environ.get("PTC_DOMAIN", "aastar.io")
EXPECTED_RELATED = sorted(
    o for o in os.environ.get("PTC_EXPECTED_RELATED_ORIGINS", "https://passport.idoris.ai").split(",") if o
)
EXPECTED_NS = sorted(
    n for n in os.environ.get("PTC_EXPECTED_NS", "cora.ns.cloudflare.com,rene.ns.cloudflare.com").split(",") if n
)
# KMS_ORIGIN 里允许出现的主机:rpId 本身、它的子域、本机开发。
ALLOWED_ORIGIN_HOSTS = [h for h in os.environ.get("PTC_ALLOWED_ORIGIN_HOSTS", f"{DOMAIN},localhost").split(",") if h]
MIN_DAYS_LEFT = int(os.environ.get("PTC_MIN_DAYS_LEFT", "60"))
KMS_UNIT = os.environ.get("PTC_KMS_UNIT", "kms-api")
RDAP_URL = os.environ.get("PTC_RDAP_URL", f"https://rdap.identitydigital.services/rdap/domain/{DOMAIN}")
STATE = os.environ.get("PTC_STATE_FILE", "/var/lib/passkey-trust-check.state")
LOG = os.environ.get("PTC_LOG_FILE", "/var/log/passkey-trust-check.log")
ALERT_ENV = os.environ.get("PTC_ALERT_ENV", "/etc/node-healthcheck.env")
REALERT_SECS = 12 * 3600


def fetch(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "passkey-trust-check", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.headers.get("Content-Type", ""), resp.read(65536)


def check_related_origins():
    url = f"https://{DOMAIN}/.well-known/webauthn"
    try:
        status, ctype, body = fetch(url)
    except Exception as e:  # noqa: BLE001 - 任何失败都算异常
        return [f"授权文件读不到 ({url}): {type(e).__name__}"]
    if status != 200:
        return [f"授权文件 HTTP {status}"]
    if "application/json" not in ctype.lower():
        return [f"授权文件 Content-Type 不是 JSON: {ctype!r}(浏览器会当作没有授权)"]
    try:
        origins = json.loads(body)["origins"]
        if not isinstance(origins, list) or not all(isinstance(o, str) for o in origins):
            raise ValueError
    except Exception:  # noqa: BLE001
        return ["授权文件内容不是预期的 JSON 结构"]
    got = sorted(origins)
    if got != EXPECTED_RELATED:
        return [f"授权名单被改动: 现在 {got}, 预期 {EXPECTED_RELATED}"]
    return []


def origin_host(origin):
    # "https://*.aastar.io" -> "*.aastar.io"; "http://localhost:*" -> "localhost"
    return (urllib.parse.urlsplit(origin).hostname or "").lower()


def host_allowed(host):
    for allowed in ALLOWED_ORIGIN_HOSTS:
        if host == allowed or host.endswith("." + allowed):
            return True
    return False


def check_kms_env():
    try:
        pid = subprocess.run(
            ["systemctl", "show", "-p", "MainPID", "--value", KMS_UNIT],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip()
        if not pid or pid == "0":
            return [f"{KMS_UNIT} 没在运行,读不到它的配置"]
        with open(f"/proc/{pid}/environ", "rb") as f:
            env = dict(
                item.split("=", 1) for item in f.read().decode("utf-8", "replace").split("\0") if "=" in item
            )
    except Exception as e:  # noqa: BLE001
        return [f"读不到 {KMS_UNIT} 的运行环境: {type(e).__name__}"]
    fails = []
    if env.get("KMS_ALLOW_LEGACY_PASSKEY") == "1":
        fails.append("KMS_ALLOW_LEGACY_PASSKEY=1: 旧签名方式已开启,它不检查来源")
    raw = env.get("KMS_ORIGIN")
    if raw is not None:
        bad = [o.strip() for o in raw.split(",") if o.strip() and not host_allowed(origin_host(o.strip()))]
        if bad:
            fails.append(f"KMS_ORIGIN 出现 {DOMAIN} 之外的来源: {bad}(这些网站拿到的签名将能操作钱包)")
    return fails


def check_domain():
    fails = []
    try:
        _, _, body = fetch(RDAP_URL)
        data = json.loads(body)
        status = [s.lower() for s in data.get("status", [])]
        if "client transfer prohibited" not in status:
            fails.append(f"域名 {DOMAIN} 的防转移锁不见了: {status}")
        exp = next((e["eventDate"] for e in data.get("events", []) if e.get("eventAction") == "expiration"), None)
        if exp is None:
            fails.append(f"域名 {DOMAIN} 查不到到期日")
        else:
            days = (time.mktime(time.strptime(exp[:19], "%Y-%m-%dT%H:%M:%S")) - time.mktime(time.gmtime())) / 86400
            if days < MIN_DAYS_LEFT:
                fails.append(f"域名 {DOMAIN} 还有 {int(days)} 天到期({exp[:10]})")
    except Exception as e:  # noqa: BLE001
        fails.append(f"域名注册信息查询失败: {type(e).__name__}")
    try:
        q = urllib.parse.urlencode({"name": DOMAIN, "type": "NS"})
        _, _, body = fetch(f"https://cloudflare-dns.com/dns-query?{q}", {"accept": "application/dns-json"})
        ns = sorted(a["data"].rstrip(".").lower() for a in json.loads(body).get("Answer", []) if a.get("type") == 2)
        if ns != EXPECTED_NS:
            fails.append(f"域名 {DOMAIN} 的 NS 记录变了: 现在 {ns}, 预期 {EXPECTED_NS}")
    except Exception as e:  # noqa: BLE001
        fails.append(f"NS 记录查询失败: {type(e).__name__}")
    return fails


def read_alert_env():
    out = {}
    try:
        with open(ALERT_ENV) as f:
            for line in f:
                line = line.strip()
                if line.startswith("export "):
                    line = line[len("export "):]
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def send_telegram(text):
    cfg = read_alert_env()
    token, chat = cfg.get("TG_TOKEN"), cfg.get("TG_CHAT")
    if not token or not chat:
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=15).read()
        return True
    except Exception:  # noqa: BLE001 - 不把 token 带进日志
        return False


def log(line):
    try:
        with open(LOG, "a") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S%z ") + line + "\n")
    except OSError:
        pass


def main():
    fails = check_related_origins() + check_kms_env() + check_domain()
    try:
        with open(STATE) as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    now = int(time.time())
    # 连续失败的轮数,不看失败文本:文本每轮都可能变(到期天数递减、某一项时好时坏),
    # 按文本比较会让告警一直被压住。旧版状态文件没有 streak,用 fails 是否非空兜底。
    prev_streak = int(state.get("streak", 1 if state.get("fails") else 0))
    prev_alerted = int(state.get("alerted_at", 0))
    if not fails:
        new_state = {"streak": 0, "alerted_at": 0}
        if prev_streak and prev_alerted:
            send_telegram("✅ Passkey 信任边界巡检已恢复正常")
        log("OK")
    else:
        new_state = {"streak": prev_streak + 1, "alerted_at": prev_alerted}
        log("FAIL " + " | ".join(fails))
        if new_state["streak"] >= 2 and now - prev_alerted >= REALERT_SECS:
            label = read_alert_env().get("NODE_LABEL", "node")
            if send_telegram(f"🚨 [{label}] Passkey 信任边界巡检异常:\n" + "\n".join("  ✗ " + x for x in fails)):
                new_state["alerted_at"] = now
    try:
        with open(STATE, "w") as f:
            json.dump(new_state, f)
    except OSError:
        pass
    if "--print" in sys.argv:
        print("OK" if not fails else "\n".join(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
