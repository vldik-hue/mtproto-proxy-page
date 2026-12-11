from pathlib import Path
import re
html=Path("index.html").read_text(encoding="utf-8")
assert html.count('id="new-pool"')==1
assert '❌ 10 не работают' not in html and '⭐ Рабочие' not in html
assert 'markWorking(' not in html and 'showWorking(' not in html
assert 'chooseNext(all,skipped,Date.now(),transport,bad)' in html
assert 'skipEndpoint(skipped,current,Date.now())' in html
assert 'proxy-skipped-endpoints-v2' in html
assert 'style="display:none"' in html or 'pool-message' in html
assert html.count('data-protocol="mtproto"')<=6
assert html.count('data-protocol="socks5"')<=2
assert 'TCP доступен' not in html
assert 'data-verified-at=' in html or 'data-protocol="mtproto"' not in html
assert 'data-region-at=' in html or 'data-protocol="mtproto"' not in html
assert 'releases/latest' in html and 'v1.11.0' not in html
assert 'Запустить новую проверку на GitHub' in html
assert 'Run workflow; нужен доступ' in html
assert 'Работа у твоего оператора не гарантирована' in html or 'не гарантирует работу у твоего оператора' in html
assert 'id="bad-proxy"' in html and 'proxy-confirmed-bad-v1' in html
assert 'Срок проверки вариантов истёк' in html
print("Simplified proxy UI tests OK")
