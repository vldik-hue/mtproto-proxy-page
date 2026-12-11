#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import base64, hashlib, html, ipaddress, json, re, socket, time, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from pathlib import Path

TIMEOUT=3.0
UA="Mozilla/5.0 MTProtoProxyPage/5.0"

PINK="https://raw.githubusercontent.com/tgproxypink/telegram-proxy-list/main/proxies.json"
RAD="https://raw.githubusercontent.com/0xRadikal/Free-Telegram-Proxy/main/"
LATEST_RELEASE="https://github.com/Regstar2/tg-ws-proxy-android/releases/latest"
COUNT=6
PREFERRED_PORTS=set(range(1,65536))
SOCKS5_COUNT=2
SOCKS5_VERIFY_LIMIT=160
SOCKS5_SOURCE=("ProxyScrape live","https://raw.githubusercontent.com/proxyscrape/free-proxy-list/main/proxies/protocols/socks5/data.txt")

def get(url,timeout=25):
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Cache-Control":"no-cache"})
    with urllib.request.urlopen(req,timeout=timeout) as r:return r.read().decode("utf-8",errors="replace")

def norm(server,port,secret,source):
    server=str(server or "").strip().rstrip(".");secret=str(secret or "").strip()
    try:port=int(port)
    except Exception:return None
    if not server or not secret or port not in PREFERRED_PORTS:return None
    qs=urllib.parse.urlencode({"server":server,"port":port,"secret":secret})
    return {"server":server,"port":port,"secret":secret,"source":source,"tg":"tg://proxy?"+qs}

def parse(text,source):
    out=[];seen=set()
    for m in re.finditer(r'(?:https?://t\.me/proxy|tg://proxy)\?[^\s<>"\']+',text,re.I):
        try:
            q=urllib.parse.parse_qs(urllib.parse.urlsplit(m.group(0)).query)
            p=norm(q.get("server",[""])[0],q.get("port",["0"])[0],q.get("secret",[""])[0],source)
            if not p:continue
            k=(p["server"].lower(),p["port"],p["secret"])
            if k not in seen:seen.add(k);out.append(p)
        except Exception:pass
    return out

def parse_socks5(text,source):
    out=[];seen=set()
    for raw in text.splitlines():
        line=raw.strip()
        if not line:continue
        if not line.lower().startswith("socks5://"):line="socks5://"+line
        try:
            u=urllib.parse.urlsplit(line)
            host=(u.hostname or "").strip().rstrip(".");port=int(u.port or 0)
            if not host or not (1<=port<=65535):continue
            user=urllib.parse.unquote(u.username or "");password=urllib.parse.unquote(u.password or "")
            k=(host.lower(),port,user,password)
            if k in seen:continue
            seen.add(k)
            out.append({"protocol":"socks5","server":host,"port":port,"user":user,"pass":password,"source":source})
        except Exception:pass
    return out

def dgroup(host):
    if re.fullmatch(r'\d+\.\d+\.\d+\.\d+',host):return host
    x=host.lower().split(".");return ".".join(x[-2:]) if len(x)>=2 else host.lower()

def fresh(stamp,clock):
    try:
        age=clock-datetime.fromisoformat(stamp.replace("Z","+00:00"))
        return timedelta(minutes=-5)<=age<=timedelta(hours=2)
    except (ValueError,TypeError,AttributeError):return False

def canonical(server,port,secret):
    host=str(server).lower().rstrip(".")
    port=int(port)
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}",host) or not 1<=port<=65535:raise ValueError("host/port")
    secret=str(secret).strip()
    if not re.fullmatch(r"[A-Za-z0-9_+/=-]{20,512}",secret):raise ValueError("secret")
    raw=bytes.fromhex(secret) if len(secret)%2==0 and re.fullmatch(r"[0-9a-fA-F]+",secret) else base64.b64decode(secret+"="*(-len(secret)%4),altchars=b"-_",validate=True)
    if not (len(raw)==16 or (len(raw)==17 and raw[0]==0xdd) or (len(raw)>17 and raw[0]==0xee)):raise ValueError("secret kind")
    return host,port,raw.hex()

def eligible(pink,stable,stamp,clock):
    if not fresh(pink.get("updated"),clock) or not fresh(stamp,clock):return []
    ranked={}
    for p in stable:
        try:
            k=canonical(p["server"],p["port"],p["secret"])
            uptime,checks=float(p["uptime"]),int(p["checks"])
            if .9<=uptime<=1 and checks>=12:ranked[k]=(uptime,checks)
        except (KeyError,ValueError,TypeError):continue
    out={}
    for p in pink.get("proxies",[]):
        try:
            if p.get("kind")!="mtproto" or not fresh(p.get("checked"),clock):continue
            u=urllib.parse.urlsplit(p["link"])
            if not ((u.scheme=="https" and u.netloc=="t.me" and u.path=="/proxy") or (u.scheme=="tg" and u.netloc=="proxy")):continue
            q=urllib.parse.parse_qs(u.query)
            k=canonical(q["server"][0],q["port"][0],q["secret"][0])
            if k not in ranked:continue
            ping=int(p["ping_ms"])
            if not 0<=ping<=10000:continue
            uptime,checks=ranked[k]
            out[k]=dict(server=k[0],port=k[1],secret=k[2],source="TGProxy Pink + Radikal Stable",
                        tg="tg://proxy?"+urllib.parse.urlencode(dict(zip(("server","port","secret"),k))),
                        moscow_ms=ping,moscow_checked=p["checked"],rad_checked=stamp,uptime=uptime,checks=checks)
        except (KeyError,ValueError,TypeError,IndexError):continue
    return sorted(out.values(),key=lambda p:(-p["uptime"],-int(len(p["secret"])>34 and p["secret"].startswith("ee")),-p["checks"],p["moscow_ms"]))

def collect():
    try:
        pink=json.loads(get(PINK))
        idx=json.loads(get(RAD+"index.json"))
        stable=json.loads(get(RAD+"stable/proxies.json"))
        if json.loads(get(RAD+"index.json")).get("updated")!=idx.get("updated"):
            print("Radikal snapshot changed; no MTProto candidates");return []
        items=eligible(pink,stable,idx.get("updated"),datetime.now(timezone.utc))
        print("eligible regional + stable intersection:",len(items))
        return items
    except Exception as e:
        print("Source error; no MTProto candidates:",type(e).__name__);return []

def verify_three(p,checker=None,sleeper=time.sleep):
    if checker is None:
        from mtproxy_checker import CheckOptions,check_proxy
        try:
            ips={row[4][0] for row in socket.getaddrinfo(p["server"],p["port"],type=socket.SOCK_STREAM)}
            if not ips or not all(ipaddress.ip_address(i).is_global for i in ips):return False
        except (OSError,ValueError):return False
        checker=lambda url:check_proxy(url,CheckOptions(connect_timeout=4,response_timeout=4))
    timings=[]
    for i in range(3):
        r=checker(p["tg"])
        if not r.ok or not r.server_nonce:return False
        timings.append(round(r.rtt_ms or 0))
        if i<2:sleeper(1)
    p["live_ms"]=timings
    p["verified_at"]=datetime.now(timezone.utc).isoformat()
    return True

def verified_pool(items):
    # Bound the work and preserve diversity. Never backfill with unchecked addresses.
    distinct=[];domains=set()
    for p in items:
        d=dgroup(p["server"])
        if d in domains:continue
        domains.add(d);distinct.append(p)
        if len(distinct)>=12:break
    with ThreadPoolExecutor(max_workers=4) as ex:
        results=list(ex.map(verify_three,distinct))
    clock=datetime.now(timezone.utc)
    selected=[p for p,ok in zip(distinct,results) if ok and fresh(p["moscow_checked"],clock) and fresh(p["rad_checked"],clock)][:COUNT]
    print("3/3 MTProto verified for page:",len(selected))
    return selected

def _recv_exact(sock,n):
    data=b""
    while len(data)<n:
        part=sock.recv(n-len(data))
        if not part:raise OSError("SOCKS5 closed connection")
        data+=part
    return data

def socks5_probe(p,target_host="149.154.167.50",target_port=443,timeout=TIMEOUT):
    started=time.perf_counter()
    try:
        with socket.create_connection((p["server"],p["port"]),timeout=timeout) as s:
            s.settimeout(timeout)
            user=str(p.get("user") or "")
            password=str(p.get("pass") or "")
            methods=b"\x00\x02" if (user or password) else b"\x00"
            s.sendall(bytes([5,len(methods)])+methods)
            ver,method=_recv_exact(s,2)
            if ver!=5 or method==0xff:return p,None
            if method==2:
                ub=user.encode("utf-8");pb=password.encode("utf-8")
                if len(ub)>255 or len(pb)>255:return p,None
                s.sendall(bytes([1,len(ub)])+ub+bytes([len(pb)])+pb)
                if _recv_exact(s,2)!=b"\x01\x00":return p,None
            elif method!=0:
                return p,None

            try:
                addr=socket.inet_aton(target_host);atyp=1
            except OSError:
                hb=target_host.encode("idna")
                if len(hb)>255:return p,None
                addr=bytes([len(hb)])+hb;atyp=3
            req=b"\x05\x01\x00"+bytes([atyp])+addr+int(target_port).to_bytes(2,"big")
            s.sendall(req)
            head=_recv_exact(s,4)
            if head[0]!=5 or head[1]!=0:return p,None
            if head[3]==1:_recv_exact(s,4)
            elif head[3]==3:_recv_exact(s,_recv_exact(s,1)[0])
            elif head[3]==4:_recv_exact(s,16)
            else:return p,None
            _recv_exact(s,2)
            return p,int((time.perf_counter()-started)*1000)
    except Exception:
        return p,None

def verify_socks5():
    label,url=SOCKS5_SOURCE
    try:candidates=parse_socks5(get(url),label)[:SOCKS5_VERIFY_LIMIT]
    except Exception as e:
        print("SOCKS5 source failed",e);return []
    passed=[]
    with ThreadPoolExecutor(max_workers=24) as ex:
        fs=[ex.submit(socks5_probe,p) for p in candidates]
        for f in as_completed(fs):
            p,ms=f.result()
            if ms is not None:
                q=dict(p);q["ms"]=ms;passed.append(q)
    passed.sort(key=lambda x:x["ms"])
    chosen=[];servers=set()
    for p in passed:
        if p["server"].lower() in servers:continue
        chosen.append(p);servers.add(p["server"].lower())
        if len(chosen)>=SOCKS5_COUNT:break
    return chosen

def pid(p):
    if p.get("protocol")=="socks5":
        raw=f"socks5|{p['server']}|{p['port']}|{p.get('user','')}|{p.get('pass','')}"
    else:
        raw=f"{p['server']}|{p['port']}|{p['secret']}"
    return hashlib.sha256(raw.encode()).hexdigest()[:8]

def main():
    chosen=verified_pool(collect())
    socks5=verify_socks5()

    # Каталог нужен сборщику обратной связи: ID -> конкретный прокси.
    catalog_path=Path("proxy_catalog.json")
    try:
        catalog=json.loads(catalog_path.read_text(encoding="utf-8")) if catalog_path.exists() else {"proxies":{}}
    except Exception:
        catalog={"proxies":{}}
    if not isinstance(catalog,dict): catalog={"proxies":{}}
    catalog.setdefault("proxies",{})
    for p in chosen:
        x=pid(p)
        catalog["proxies"][x]={
            "protocol":"mtproto","server":p["server"],"port":p["port"],"secret":p["secret"],
            "source":p["source"],"last_seen":datetime.now(timezone.utc).isoformat(),
            "verified_at":p["verified_at"],"moscow_checked":p["moscow_checked"],"uptime":p["uptime"],"checks":p["checks"],"live_ms":p["live_ms"]
        }
    for p in socks5:
        x=pid(p)
        catalog["proxies"][x]={
            "protocol":"socks5","server":p["server"],"port":p["port"],"user":p.get("user",""),"pass":p.get("pass",""),
            "source":p["source"],"last_seen":datetime.now(timezone.utc).isoformat()
        }
    # Ограничиваем историю последними 500 ID.
    items=list(catalog["proxies"].items())
    if len(items)>500:
        items=sorted(items,key=lambda kv:kv[1].get("last_seen",""),reverse=True)[:500]
        catalog["proxies"]=dict(items)
    catalog_path.write_text(json.dumps(catalog,ensure_ascii=False,indent=2),encoding="utf-8")
    generated_iso=datetime.now(timezone.utc).isoformat()
    now=datetime.now(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M UTC+3")
    cards=[]
    for i,p in enumerate(chosen,1):
        x=pid(p);typ="dd" if p["secret"].lower().startswith("dd") else ("ee" if p["secret"].lower().startswith("ee") else "other")
        cards.append(f'''<div class="card" data-proxy-id="{x}" data-index="{i-1}" data-source="{html.escape(p["source"],quote=True)}" data-port="{p["port"]}" data-kind="{typ}" data-server="{html.escape(p["server"],quote=True)}" data-domain="{html.escape(dgroup(p["server"]),quote=True)}" data-secret="{html.escape(p["secret"],quote=True)}" data-protocol="mtproto" data-verified-at="{html.escape(p['verified_at'],quote=True)}" data-region-at="{html.escape(p['moscow_checked'],quote=True)}" style="display:none">
        <div class="top">
          <div class="num">#{i}</div>
          <div class="host">{html.escape(p["server"])}:{p["port"]}</div>
          <span id="status-{x}" class="status"></span>
        </div>
        <div class="meta">MTProto · {typ.upper()} · 3/3 MTProto · Москва {p["moscow_ms"]} мс · Radikal {p["uptime"]:.0%} ({p["checks"]} проверок)</div>
        <div class="actions">
          <a class="btn open" data-attempt-link href="{html.escape(p["tg"],quote=True)}">▶ Подключить</a>
        </div>
        </div>''')
    for i,p in enumerate(socks5,1):
        x=pid(p)
        qs={"server":p["server"],"port":p["port"]}
        if p.get("user"):qs["user"]=p["user"]
        if p.get("pass"):qs["pass"]=p["pass"]
        link="tg://socks?"+urllib.parse.urlencode(qs)
        cards.append(f'''<div class="card" data-proxy-id="{x}" data-index="{i-1}" data-source="{html.escape(p["source"],quote=True)}" data-port="{p["port"]}" data-kind="socks5" data-server="{html.escape(p["server"],quote=True)}" data-domain="{html.escape(dgroup(p["server"]),quote=True)}" data-secret="" data-user="{html.escape(p.get("user",""),quote=True)}" data-pass="{html.escape(p.get("pass",""),quote=True)}" data-protocol="socks5" style="display:none">
        <div class="top">
          <div class="num">S{i}</div>
          <div class="host">{html.escape(p["server"])}:{p["port"]}</div>
          <span id="status-{x}" class="status"></span>
        </div>
        <div class="meta">SOCKS5 · handshake + Telegram CONNECT OK · {p["ms"]} мс · {html.escape(p["source"])}</div>
        <div class="actions">
          <a class="btn open" data-attempt-link href="{html.escape(link,quote=True)}">▶ Подключить</a>
        </div>
        </div>''')

    page=f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Telegram — прокси</title>
    <style>
    *{{box-sizing:border-box}}body{{font:16px Arial,sans-serif;max-width:520px;margin:auto;padding:20px 14px;background:#f3f5f7;color:#202124}}
    h1{{font-size:23px;margin:0 0 8px}}.lead,.meta,.hint{{font-size:12px;color:#61666b;line-height:1.5}}
    .card,section{{background:#fff;border-radius:14px;padding:16px;margin:12px 0;box-shadow:0 1px 7px #0001}}
    .top{{display:flex;align-items:center;gap:8px}}.num,.status{{display:none}}.host{{font-weight:700;overflow-wrap:anywhere}}.meta{{margin-top:8px}}
    .btn{{display:block;width:100%;border:0;border-radius:10px;text-align:center;padding:14px 10px;font-size:16px;font-weight:700;text-decoration:none;cursor:pointer}}
    .open{{background:#229ed9;color:white;margin-top:14px}}.refresh{{background:#fff;border:1px solid #b9c4cf;color:#22435d;margin:12px 0}}
    a{{color:#176caa}}details{{margin-top:20px}}summary{{cursor:pointer;font-weight:700}}.hint{{margin:10px 0}}.reserve a{{display:block;margin:9px 0}}[hidden]{{display:none!important}}
    </style></head><body>
    <h1>Telegram — прокси</h1>
    <div class="lead">Обновлено: {now}. Показываем один вариант за раз.</div>
    <section id="pool-message" aria-live="polite">Загрузка проверенных вариантов…</section>
    {''.join(cards)}
    <section id="saved-proxy" hidden><div class="host" id="saved-host"></div><div class="meta" id="saved-meta"></div><a class="btn open" id="saved-link">▶ Подключить</a></section>
    <button id="save-proxy" hidden style="background:none;border:0;color:#176caa;cursor:pointer;padding:5px 0">Сохранить рабочий прокси</button>
    <button id="bad-proxy" hidden style="background:none;border:0;color:#a33;cursor:pointer;padding:5px 0">Не работает</button>
    <button class="btn refresh" id="new-pool">↻ Новый пул</button>
    <div class="hint">Новый пул пропускает текущий адрес и показывает следующий, если он есть. Пропущенный адрес может вернуться только после новой проверки из обеих сетей и не раньше чем через час. Подтверждённые нерабочие исключаются на 7 дней. Проверка из другой сети не гарантирует работу у твоего оператора.</div>
    <div id="rebuild" hidden class="hint"><a href="https://github.com/vldik-hue/mtproto-proxy-page/actions/workflows/update-page.yml" target="_blank" rel="noopener">Запустить новую проверку на GitHub</a> (Run workflow; нужен доступ к репозиторию). Запланировано каждый час, возможны задержки.</div>
    <div class="hint" id="fallback" hidden>Пока нет свежего пула: <a href="{LATEST_RELEASE}">TgWsProxy</a> · <a href="https://tgproxy.pink/">TGProxy Pink</a> · <a href="https://0xradikal.github.io/Free-Telegram-Proxy/">Radikal</a>. Это отдельные источники, а не проверенные нами варианты.</div>
    <details class="reserve"><summary>Другие способы подключения</summary>
    <a href="{LATEST_RELEASE}">Последний официальный релиз TgWsProxy для Android</a>
    <a href="https://0xradikal.github.io/Free-Telegram-Proxy/">Radikal Top 100</a>
    <a href="https://iwizard7.github.io/MTProxy_list/">MTProxy_list</a>
    <button class="btn refresh" id="switch-transport">Показать резерв SOCKS5</button>
    <div class="hint">SOCKS5: проверка handshake + CONNECT, не полноценный MTProto-тест.</div>
    </details>
    <noscript>Для выбора следующего прокси включи JavaScript. Резервные ссылки доступны без него.</noscript>
    <script type="module">
    import {{ loadFeedback }} from './learning.js';
    import {{ chooseNext, freshCandidates, endpoint, skipEndpoint, validSaved, savedLink }} from './simple_pool.js?v=3';
    const GENERATED_AT='{generated_iso}';
    const cards=Array.from(document.querySelectorAll('[data-proxy-id]'));
    const all=cards.map(card=>({{id:card.dataset.proxyId,server:card.dataset.server,port:card.dataset.port,
      protocol:card.dataset.protocol,secret:card.dataset.secret,verifiedAt:card.dataset.verifiedAt||GENERATED_AT,
      regionAt:card.dataset.regionAt||GENERATED_AT,card}}));
    const key='proxy-skipped-endpoints-v2';
    let skipped={{}};
    try{{skipped=JSON.parse(localStorage.getItem(key)||'{{}}')||{{}};}}catch{{}}
    const savedKey='proxy-personal-confirmed-v1';
    let saved=null;
    try{{saved=JSON.parse(localStorage.getItem(savedKey)||'null');}}catch{{}}
    let transport='mtproto',current=null;
    function setSaved(p){{saved=p;try{{if(p)localStorage.setItem(savedKey,JSON.stringify(p));else localStorage.removeItem(savedKey);}}catch{{}}}}
    const badKey='proxy-confirmed-bad-v1';
    let bad={{}};
    try{{bad=JSON.parse(localStorage.getItem(badKey)||'{{}}')||{{}};}}catch{{}}
    const seen=new Set();
    for(const e of loadFeedback(localStorage).events||[]) {{
      const id=(e.protocol||'mtproto')+':'+e.id;
      if(seen.has(id))continue;seen.add(id);
      if(e.kind==='bad'&&e.server&&e.port) {{
        const k=endpoint(e);bad[k]=Math.max(Number(bad[k])||0,Date.parse(e.at)||0);
      }}
    }}
    function render(){{
      cards.forEach(c=>c.style.display='none');
      const pin=transport==='mtproto'&&validSaved(saved,Date.now())?saved:null;
      current=pin||chooseNext(all,skipped,Date.now(),transport,bad);
      const savedBox=document.getElementById('saved-proxy');
      savedBox.hidden=!pin;
      if(pin){{
        document.getElementById('saved-host').textContent=pin.server+':'+pin.port;
        document.getElementById('saved-meta').textContent='Работал у тебя '+new Date(pin.confirmedAt).toLocaleString('ru-RU')+'. Повторная проверка не гарантирована.';
        document.getElementById('saved-link').href=savedLink(pin);
      }}
      document.getElementById('save-proxy').hidden=!current||Boolean(pin)||transport!=='mtproto';
      document.getElementById('bad-proxy').hidden=!current;
      document.getElementById('fallback').hidden=Boolean(current);
      const msg=document.getElementById('pool-message');
      const rebuild=document.getElementById('rebuild');
      const mode=document.getElementById('switch-transport');
      mode.textContent=transport==='mtproto'?'Показать резерв SOCKS5':'Вернуться к MTProto';
      msg.hidden=Boolean(current);rebuild.hidden=Boolean(current);
      if(current?.card) current.card.style.display='block';
      if(!current){{
        const fresh=freshCandidates(all,Date.now(),transport).length;
        const total=all.filter(p=>p.protocol===transport).length;
        const reason=fresh?'Свежие варианты уже пропущены или отмечены нерабочими.':total?'Срок проверки вариантов истёк.':'Сборка не нашла подходящих вариантов.';
        msg.textContent=reason+' Последняя сборка: '+new Date(GENERATED_AT).toLocaleString('ru-RU')+'. Ожидается новая проверка.';
      }}
    }}
    document.getElementById('save-proxy').addEventListener('click',()=>{{
      if(current?.card&&transport==='mtproto'){{
        const p={{server:current.server,port:current.port,secret:current.secret,protocol:'mtproto',confirmedAt:new Date().toISOString()}};
        if(validSaved(p,Date.now())){{setSaved(p);render();}}
      }}
    }});
    document.getElementById('bad-proxy').addEventListener('click',()=>{{
      if(!current)return;
      bad=skipEndpoint(bad,current,Date.now());
      if(saved&&endpoint(saved)===endpoint(current))setSaved(null);
      try{{localStorage.setItem(badKey,JSON.stringify(bad));}}catch{{}}
      render();
    }});
    document.getElementById('new-pool').addEventListener('click',()=>{{
      if(current){{
        skipped=skipEndpoint(skipped,current,Date.now());
        if(saved&&endpoint(saved)===endpoint(current))setSaved(null);
        try{{localStorage.setItem(key,JSON.stringify(skipped));}}catch{{}}
        render();
      }} else {{
        const url=new URL(location.href);url.searchParams.set('refresh',String(Date.now()));location.replace(url.toString());
      }}
    }});
    document.getElementById('switch-transport').addEventListener('click',()=>{{
      transport=transport==='mtproto'?'socks5':'mtproto';render();
    }});
    window.addEventListener('pageshow',render);
    async function checkNewBuild(){{
      render();if(current)return;
      try{{
        const url=new URL('index.html',location.href);url.searchParams.set('refresh',String(Date.now()));
        const response=await fetch(url,{{cache:'no-store'}});if(!response.ok)return;
        const match=(await response.text()).match(/const GENERATED_AT='([^']+)'/);
        if(match&&Date.parse(match[1])>Date.parse(GENERATED_AT))location.replace(url.toString());
      }}catch{{}}
    }}
    setInterval(checkNewBuild,60000);
    render();
    </script></body></html>'''
    Path("index.html").write_text(page,encoding="utf-8")

if __name__=="__main__":main()
