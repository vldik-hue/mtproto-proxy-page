#!/usr/bin/env python3
from pathlib import Path
import re

html = Path("index.html").read_text(encoding="utf-8")

m = re.search(r'<div class="controls-inner">(.*?)</div>', html, re.S)
assert m, "controls-inner block not found"
controls = m.group(1)

for label in ("❌ 10 не работают", "⭐ Рабочие", "🔄 Новый пул"):
    assert label in controls, f"missing compact control: {label}"

assert controls.count('class="btn ') == 3, "bottom panel must have exactly three equal controls in one row"
assert 'class="btn refresh"' not in html.replace(controls, ""), "refresh control must live inside controls-inner"

print("UI control layout OK")


assert 'id="working-reserve"' in html, "working reserve container must exist"
assert 'data-working-reserve' in html, "working reserve rows need a stable hook"
print("working reserve UI hooks OK")


assert 'Все кандидаты этого пула проверены' in html, "stable exhausted-pool copy must exist"
assert 'Следующее автообновление' in html, "exhausted state must show next refresh guidance"
print("exhausted pool UI copy OK")


assert "confirmWorking(''+item.id+'')" not in html, "generated reserve button quoting must not be malformed"
assert 'data-confirm-id' in html, "reserve confirmation must use data attribute hook"
print("working reserve confirm hook OK")


assert 'data-attempt-link' in html, "primary proxy action must expose an attempt hook"
assert '↗ Открыт' in html, "attempted badge copy must exist"
assert '.attempted' in html, "attempted card styling must exist"
assert 'Открыто ' in html and 'Работает ' in html and 'Осталось ' in html, "progress summary copy must exist"
print("attempted/progress UI hooks OK")


assert 'data-transport="mtproto"' in html, "MTProto tab must exist"
assert 'data-transport="socks5"' in html, "SOCKS5 tab must exist"
assert 'data-transport="web"' in html, "WEB tab must exist"
assert 'WEB · скоро' in html, "WEB tab must be visibly disabled/pending"
print("transport tabs UI hooks OK")


socks_count = len(re.findall(r'data-protocol="socks5"', html))
assert socks_count <= 10, f"SOCKS5 diagnostic pool must be capped at 10, got {socks_count}"
assert ('tg://socks?' in html) or ('SOCKS5: нет диагностических кандидатов' in html), "SOCKS5 mode must provide candidates or explicit empty state"
print("SOCKS5 diagnostic UI constraints OK")


assert 'buildProxyLink(item)' in html, "working reserve must build transport-specific reconnect links"
assert "item.protocol.toUpperCase()" in html, "working reserve must show protocol label"
print("transport-aware working reserve UI OK")


assert 'id="diagnostic-summary"' in html, "transport diagnostic summary must exist"
assert 'SOCKS5 не прошёл контрольный тест' in html, "failed SOCKS5 diagnostic guidance must be wired into UI"
print("diagnostic decision UI OK")


assert 'Telegram — рабочий доступ' in html, "access hub heading must exist"
assert 'Основной маршрут: TgWsProxy → Cloudflare/WebSocket' in html, "TgWsProxy route must remain the primary status"
assert 'arm64-v8a.apk' in html or '/releases/latest' in html, "latest ARM64 APK or releases/latest fallback must be present"
assert 'Samsung / Android ARM64' in html, "download CTA must clearly target Android ARM64"
assert 'MTProto / SOCKS5 — проверенный резерв' in html, "verified reserve heading must exist"
assert html.index('Telegram — рабочий доступ') < html.index('data-transport="mtproto"'), "working WSS route must appear before legacy proxy tabs"
print("Telegram access hub UI OK")


assert '✅ Проверенные MTProto' in html, "verified MTProto section must exist"
assert 'req_pq_multi → resPQ' in html, "UI must explain full Telegram handshake"
assert 'TCP-порту' in html, "UI must explicitly reject TCP-only verification as sufficient"
print("verified MTProto UI OK")


# TgWsProxy must never pin an obsolete APK. The generated page should expose the
# latest resolved version and a stable fallback to GitHub Releases.
assert 'v1.11.0' not in html, "obsolete TgWsProxy v1.11.0 must not be pinned"
assert 'data-tgwsproxy-version=' in html, "resolved TgWsProxy version must be visible in markup"
assert '/Regstar2/tg-ws-proxy-android/releases/latest' in html, "latest-release fallback link must exist"
assert 'Если Telegram завис на «Подключение…»' in html, "stuck-connection guidance must be visible"
assert 'Сначала обнови TgWsProxy' in html, "update-first recovery step must be visible"

# Keep the complete fallback ladder: app update -> fresh channel proxies ->
# new pool -> MTProto/SOCKS5 reserve.
for label in ('✅ Проверенные MTProto', '🔄 Новый пул', 'MTProto', 'SOCKS5'):
    assert label in html, f"missing fallback option: {label}"
assert html.index('Сначала обнови TgWsProxy') < html.index('✅ Проверенные MTProto'), "app update must be the first recovery step"
print("TgWsProxy update + proxy fallback ladder OK")
