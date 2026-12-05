#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import base64, hashlib, html, ipaddress, json, re, socket, time, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from pathlib import Path

COUNT=200
TIMEOUT=3.0
UA="Mozilla/5.0 MTProtoProxyPage/5.0"

PINK="https://raw.githubusercontent.com/tgproxypink/telegram-proxy-list/main/proxies.json"
RAD="https://raw.githubusercontent.com/0xRadikal/Free-Telegram-Proxy/main/"
LATEST_RELEASE="https://github.com/Regstar2/tg-ws-proxy-android/releases/latest"
COUNT=6
PREFERRED_PORTS=set(range(1,65536))
SOCKS5_COUNT=5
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
        cards.append(f'''<div class="card" data-proxy-id="{x}" data-index="{i-1}" data-source="{html.escape(p["source"],quote=True)}" data-port="{p["port"]}" data-kind="{typ}" data-server="{html.escape(p["server"],quote=True)}" data-domain="{html.escape(dgroup(p["server"]),quote=True)}" data-secret="{html.escape(p["secret"],quote=True)}" data-protocol="mtproto">
        <div class="top">
          <div class="num">#{i}</div>
          <div class="host">{html.escape(p["server"])}:{p["port"]}</div>
          <span id="status-{x}" class="status"></span>
        </div>
        <div class="meta">MTProto · {typ.upper()} · 3/3 MTProto · Москва {p["moscow_ms"]} мс · Radikal {p["uptime"]:.0%} ({p["checks"]} проверок)</div>
        <div class="actions">
          <a class="btn open" data-attempt-link href="{html.escape(p["tg"],quote=True)}">▶ Проверить</a>
          <button class="btn good" onclick="markWorking('{x}')">✅ Работает</button>
        </div>
        </div>''')
    if not cards:cards=['<div class="card"><b>Сейчас нет MTProto, прошедших все проверки.</b></div>']
    for i,p in enumerate(socks5,1):
        x=pid(p)
        qs={"server":p["server"],"port":p["port"]}
        if p.get("user"):qs["user"]=p["user"]
        if p.get("pass"):qs["pass"]=p["pass"]
        link="tg://socks?"+urllib.parse.urlencode(qs)
        cards.append(f'''<div class="card" data-proxy-id="{x}" data-index="{i-1}" data-source="{html.escape(p["source"],quote=True)}" data-port="{p["port"]}" data-kind="socks5" data-server="{html.escape(p["server"],quote=True)}" data-domain="{html.escape(dgroup(p["server"]),quote=True)}" data-secret="" data-user="{html.escape(p.get("user",""),quote=True)}" data-pass="{html.escape(p.get("pass",""),quote=True)}" data-protocol="socks5">
        <div class="top">
          <div class="num">S{i}</div>
          <div class="host">{html.escape(p["server"])}:{p["port"]}</div>
          <span id="status-{x}" class="status"></span>
        </div>
        <div class="meta">SOCKS5 · handshake + Telegram CONNECT OK · {p["ms"]} мс · {html.escape(p["source"])}</div>
        <div class="actions">
          <a class="btn open" data-attempt-link href="{html.escape(link,quote=True)}">▶ Проверить</a>
          <button class="btn good" onclick="markWorking('{x}')">✅ Работает</button>
        </div>
        </div>''')
    socks_empty='<div class="card" id="socks5-empty" data-empty-transport="socks5" style="display:none"><b>SOCKS5: нет диагностических кандидатов.</b> Источник обновится автоматически.</div>'

    page=f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Telegram — рабочий доступ</title><style>
    *{{box-sizing:border-box}}
    body{{font-family:Arial,sans-serif;max-width:760px;margin:auto;padding:10px 10px 108px;background:#f3f5f7;color:#202124}}
    h1{{font-size:20px;margin:2px 0 4px}}
    .lead{{color:#5f6368;line-height:1.3;font-size:12px;margin-bottom:8px}}
    .progress{{background:#fff;border-radius:10px;padding:7px 9px;margin:8px 0;font-weight:700;font-size:12px;box-shadow:0 1px 5px #0001}}
    .card{{background:#fff;border-radius:10px;padding:8px 9px;margin:6px 0;box-shadow:0 1px 6px #0001;transition:background .15s,border-color .15s}}
    .card.attempted{{background:#eef4f8;outline:1px solid #b9cfdd}}
    .top{{display:grid;grid-template-columns:30px 1fr auto;gap:5px;align-items:center}}
    .num{{font-weight:800;color:#777;font-size:12px}}
    .host{{font-weight:800;overflow-wrap:anywhere;font-size:13px;line-height:1.15}}
    .status{{font-size:10px;font-weight:800;white-space:nowrap}}
    .meta{{font-size:10px;color:#777;margin:3px 0 0 35px;overflow-wrap:anywhere;line-height:1.15}}
    .actions{{display:grid;grid-template-columns:1fr 1fr;gap:5px;margin-top:6px}}
    .btn{{border:0;border-radius:8px;padding:8px 7px;color:#fff;font-weight:800;text-decoration:none;cursor:pointer;text-align:center;font-size:12px;line-height:1.1}}
    .open{{background:#229ed9}} .good{{background:#2e9d53}} .badbatch{{background:#c64747}} .working{{background:#6b55c9}} .refresh{{background:#555;display:flex;align-items:center;justify-content:center}}
    .controls{{position:fixed;left:0;right:0;bottom:0;background:#fff;border-top:1px solid #ddd;padding:7px 9px 8px;z-index:20;box-shadow:0 -3px 12px #0002}}
    .controls-inner{{max-width:760px;margin:auto;display:grid;grid-template-columns:repeat(3,1fr);gap:7px}}
    .sendhint{{font-size:10px;color:#666;margin-top:5px;line-height:1.2}}
    .sourcebox{{font-size:10px;color:#666;background:#fff;border-radius:10px;padding:7px 8px;margin-top:8px;line-height:1.2}}
    .transport-tabs{{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin:8px 0}}
    .transport-tab{{border:0;border-radius:9px;padding:9px 5px;background:#e4e7eb;color:#3c4043;font-weight:800;font-size:12px;cursor:pointer}}
    .transport-tab.active{{background:#229ed9;color:#fff}}
    .transport-tab:disabled{{opacity:.55;cursor:not-allowed}}
    .access-hero{{background:#fff;border-radius:14px;padding:14px;margin:4px 0 14px;box-shadow:0 1px 8px #0001}}
    .access-title{{font-size:21px;font-weight:900;margin-bottom:5px}}
    .access-ok{{font-size:13px;font-weight:800;margin:8px 0;color:#1f7a43}}
    .access-steps{{font-size:12px;line-height:1.45;margin:8px 0;color:#444}}
    .download{{display:block;background:#229ed9;color:#fff;text-decoration:none;font-weight:900;text-align:center;border-radius:10px;padding:11px 10px;margin:10px 0 7px}}
    .access-note{{font-size:10px;line-height:1.35;color:#666}}
    .diag-title{{font-size:15px;font-weight:900;margin:15px 0 5px}}
    @media(max-width:520px){{
      body{{padding:8px 7px 105px}}
      h1{{font-size:18px}}
      .actions{{grid-template-columns:1fr 1fr}}
      .meta{{margin-left:0;font-size:9px}}
      .top{{grid-template-columns:28px 1fr auto}}
      .controls-inner{{grid-template-columns:repeat(3,1fr)}}
    }}
    </style></head><body>
    <section class="access-hero">
      <div class="access-title">Telegram — рабочий доступ</div>
      <div class="access-ok">Альтернативный маршрут: TgWsProxy → Cloudflare/WebSocket</div>
      <div class="access-steps">
        1. Установи TgWsProxy на Android.<br>
        2. Оставь основной маршрут <b>cf_proxy_ws</b>; свой Cloudflare Worker не обязателен.<br>
        3. Запусти локальный прокси и примени его в Telegram.<br>
        4. Если всё уже установлено и работает — просто запускай TgWsProxy перед Telegram.
      </div>
      <a class="download" href="{LATEST_RELEASE}">⬇ Последний официальный релиз TgWsProxy для Android</a>
      <div class="access-note">Выбирай ARM64 APK из официального релиза. При зависании обнови приложение и перезапусти. Для клона Telegram можно попробовать проверенный внешний MTProto ниже.</div>
    </section>

    <div class="diag-title">MTProto / SOCKS5 — диагностика и резерв</div>
    <div class="lead">Обновлено: {now}. MTProto: свежая проверка источника из Москвы, Radikal Stable ≥90% и минимум 12 проверок, затем три живых MTProto-проверки. Не более 6 кандидатов. SOCKS5 — отдельно, handshake + CONNECT к Telegram. Работа у твоего оператора не гарантирована.</div>
    <div class="transport-tabs">
      <button class="transport-tab" data-transport="mtproto">MTProto</button>
      <button class="transport-tab" data-transport="socks5">SOCKS5</button>
      <button class="transport-tab" data-transport="web" disabled>WEB · скоро</button>
    </div>
    <div class="progress" id="progress-summary">Открыто 0 · Работает 0 · Осталось 0</div>
    <div class="sourcebox" id="diagnostic-summary">Диагностика транспорта ещё не начата.</div>
    <div class="progress" id="progress">Загрузка...</div>
    {''.join(cards)}
    {socks_empty}
    <div class="sourcebox" id="learn-summary">Обучение: пока нет подтверждённых результатов.</div>
    <div class="sourcebox" id="source-summary">Статистика по источникам появится после первых оценок.</div>
    <div id="working-reserve" data-working-reserve style="display:none"></div>
    <div class="controls">
      <div class="controls-inner">
        <button class="btn badbatch" onclick="rejectCurrentBatch()">❌ 10 не работают</button>
        <button class="btn working" onclick="showWorking()">⭐ Рабочие</button>
        <a class="btn refresh" href="https://github.com/vldik-hue/mtproto-proxy-page/actions/workflows/update-page.yml" target="_blank" rel="noopener">🔄 Новый пул</a>
      </div>
      <div class="sendhint">Нерабочая десятка исчезнет сразу, и откроется следующая. Уже отмеченные «✅ Работает» не будут сброшены. «Новый пул сейчас» откроет GitHub Actions — там нажми Run workflow.</div>
    </div>
    <script type="module">
    import {{ loadFeedback, saveFeedback, recordFeedback, selectBatch, rejectBatch, workingReserve, poolStatus, loadInteractionState, saveInteractionState, markAttempted, isAttempted, transportProgress, activeTransport, setActiveTransport, candidatesForTransport, buildProxyLink, diagnosticStatus }} from './learning.js';

    const BATCH_SIZE=10;
    const GENERATED_AT='{generated_iso}';
    const SOCKS_FAILED_COPY='SOCKS5 не прошёл контрольный тест — не расширяем перебор; переходим к WEB.';
    const allCards=Array.from(document.querySelectorAll('[data-proxy-id]'));
    const candidates=allCards.map(card=>({{
      id:card.dataset.proxyId||'',
      server:card.dataset.server||'',
      port:card.dataset.port||'',
      source:card.dataset.source||'',
      domain:card.dataset.domain||'',
      secret:card.dataset.secret||'',
      user:card.dataset.user||'',
      pass:card.dataset.pass||'',
      kind:card.dataset.kind||'',
      protocol:card.dataset.protocol||'mtproto'
    }}));
    let feedback=loadFeedback(localStorage);
    let interaction=loadInteractionState(localStorage);
    let currentTransport=activeTransport(localStorage);
    if(currentTransport==='web') currentTransport='mtproto';

    function latestKind(id,protocol=currentTransport){{
      const e=(feedback.events||[]).find(x=>x.id===id && (x.protocol||'mtproto')===protocol);
      return e?e.kind:'';
    }}

    function scopedCandidates(){{
      return candidatesForTransport(candidates,currentTransport);
    }}

    function scopedCards(){{
      return allCards.filter(c=>(c.dataset.protocol||'mtproto')===currentTransport);
    }}

    function paintTabs(){{
      document.querySelectorAll('[data-transport]').forEach(btn=>{{
        btn.classList.toggle('active',btn.dataset.transport===currentTransport);
      }});
    }}

    let migrated=false;
    for(const card of allCards){{
      const id=card.dataset.proxyId;
      const legacy=localStorage.getItem('proxy-rating-'+id);
      if((legacy==='good'||legacy==='bad') && !latestKind(id,'mtproto')){{
        const candidate=scopedCandidates().find(x=>x.id===id);
        if(candidate){{
          feedback=recordFeedback(feedback,candidate,legacy,new Date().toISOString());
          migrated=true;
        }}
      }}
    }}
    if(migrated) saveFeedback(localStorage,feedback);

    function paint(id,v){{
      const e=document.getElementById('status-'+id);
      const card=allCards.find(c=>c.dataset.proxyId===id);
      if(!e||!card)return;
      const attempted=isAttempted(interaction,id,card.dataset.protocol||'mtproto');
      card.classList.toggle('attempted',attempted && v!=='good');
      e.textContent=v==='good'?'✓ рабочий':v==='bad'?'✕ нерабочий':attempted?'↗ Открыт':'';
      e.style.color=v==='good'?'#2e9d53':v==='bad'?'#c64747':attempted?'#386a8a':'#666';
    }}

    function markAttemptFromLink(card){{
      const id=card.dataset.proxyId;
      const protocol=card.dataset.protocol||'mtproto';
      interaction=markAttempted(interaction,id,protocol,new Date().toISOString());
      saveInteractionState(localStorage,interaction);
      paint(id,latestKind(id,protocol));
      updateProgressSummary();
    }}

    function updateProgressSummary(){{
      const p=transportProgress(candidates,feedback,interaction,currentTransport);
      const el=document.getElementById('progress-summary');
      if(el)el.textContent='Открыто '+p.attempted+' · Работает '+p.working+' · Осталось '+p.remaining;
      const d=diagnosticStatus(currentTransport,p);
      const diag=document.getElementById('diagnostic-summary');
      if(diag)diag.textContent=(currentTransport==='socks5' && d.status==='failed')?SOCKS_FAILED_COPY:d.message;
    }}

    function markWorking(id){{
      const candidate=candidates.find(x=>x.id===id);
      if(!candidate)return;
      if(latestKind(id,candidate.protocol||'mtproto')!=='good'){{
        feedback=recordFeedback(feedback,candidate,'good',new Date().toISOString());
        saveFeedback(localStorage,feedback);
      }}
      localStorage.setItem('proxy-rating-'+id,'good');
      paint(id,'good');
      renderBatch();
    }}

    function updateLearnSummary(){{
      const good=(feedback.events||[]).filter(e=>e.kind==='good' && (e.protocol||'mtproto')===currentTransport);
      const bad=(feedback.events||[]).filter(e=>e.kind==='bad' && (e.protocol||'mtproto')===currentTransport);
      const el=document.getElementById('learn-summary');
      if(!el)return;
      if(!good.length){{
        el.textContent='Обучение: подтверждённых рабочих пока нет · отбраковано '+bad.length;
        return;
      }}
      const ports={{}},sources={{}},domains={{}};
      good.forEach(e=>{{
        ports[e.port]=(ports[e.port]||0)+1;
        sources[e.source]=(sources[e.source]||0)+1;
        domains[e.domain]=(domains[e.domain]||0)+1;
      }});
      const top=o=>Object.entries(o).sort((a,b)=>b[1]-a[1])[0];
      const p=top(ports),s=top(sources),d=top(domains);
      el.innerHTML='<b>Обучение:</b> рабочих '+good.length+' · плохих '+bad.length+
        (p?' · лучший порт '+p[0]:'')+
        (s?' · источник '+s[0]:'')+
        (d?' · семья '+d[0]:'');
    }}

    function updateSourceSummary(){{
      const rows=[];
      for(const [key,stat] of Object.entries(feedback.stats||{{}})){{
        if(!key.startsWith('source:'))continue;
        rows.push([key.slice(7),stat.good||0,stat.bad||0]);
      }}
      rows.sort((a,b)=>(b[1]-b[2])-(a[1]-a[2]));
      const el=document.getElementById('source-summary');
      if(!el)return;
      if(!rows.length){{el.textContent='Статистика по источникам появится после первых оценок.';return;}}
      el.innerHTML='<b>Локально по источникам:</b> '+rows.map(r=>r[0]+': ✅ '+r[1]+' / ❌ '+r[2]).join(' · ');
    }}

    function renderBatch(){{
      const reserveBox=document.getElementById('working-reserve');
      if(reserveBox){{reserveBox.style.display='none';reserveBox.innerHTML='';}}
      const socksEmpty=document.getElementById('socks5-empty');
      if(socksEmpty)socksEmpty.style.display='none';
      allCards.forEach(c=>c.style.display='none');
      paintTabs();
      const scoped=scopedCandidates();
      const selected=selectBatch(scoped,feedback,BATCH_SIZE,Date.now(),interaction,currentTransport);
      if(!selected.length){{
        if(currentTransport==='socks5' && socksEmpty)socksEmpty.style.display='block';
        const status=poolStatus(scoped,feedback,GENERATED_AT,Date.now());
        const next=new Date(status.nextRefreshAt).toLocaleTimeString('ru-RU',{{hour:'2-digit',minute:'2-digit'}});
        const pr=document.getElementById('progress');
        if(pr)pr.textContent='Все кандидаты этого пула проверены · отбраковано '+status.rejected+' · Следующее автообновление около '+next;
        updateLearnSummary();
        updateSourceSummary();
        return;
      }}
      const ids=new Set(selected.map(x=>x.id));
      scopedCards().filter(c=>ids.has(c.dataset.proxyId)).forEach(c=>{{
        c.style.display='block';
        paint(c.dataset.proxyId,latestKind(c.dataset.proxyId,currentTransport));
      }});
      const badIds=new Set((feedback.events||[]).filter(e=>e.kind==='bad' && (e.protocol||'mtproto')===currentTransport).map(e=>e.id));
      const goodIds=new Set((feedback.events||[]).filter(e=>e.kind==='good' && (e.protocol||'mtproto')===currentTransport).map(e=>e.id));
      const pr=document.getElementById('progress');
      if(pr)pr.textContent='Сейчас '+selected.length+' · отбраковано '+badIds.size+' · рабочих '+goodIds.size+' · 8 лучших + 2 новых';
      updateLearnSummary();
      updateSourceSummary();
      updateProgressSummary();
    }}

    function rejectCurrentBatch(){{
      const visible=scopedCards().filter(c=>c.style.display!=='none');
      const ids=visible.map(c=>c.dataset.proxyId);
      feedback=rejectBatch(feedback,scopedCandidates(),ids,new Date().toISOString());
      for(const id of ids){{
        if(latestKind(id,currentTransport)==='bad' && currentTransport==='mtproto') localStorage.setItem('proxy-rating-'+id,'bad');
      }}
      saveFeedback(localStorage,feedback);
      renderBatch();
      window.scrollTo({{top:0,behavior:'smooth'}});
    }}

    function ageLabel(item){{
      if(item.ageBand==='today')return 'сегодня';
      if(item.ageBand==='yesterday')return 'вчера';
      if(item.ageBand==='recent'){{
        const days=Math.max(2,Math.floor((Date.now()-Date.parse(item.lastGoodAt))/86400000));
        return days+' дн. назад';
      }}
      return 'давно';
    }}

    function showWorking(){{
      allCards.forEach(c=>c.style.display='none');
      const box=document.getElementById('working-reserve');
      const scoped=scopedCandidates();
      const catalog=Object.fromEntries(scoped.map(x=>[x.id,x]));
      const reserve=workingReserve(feedback,catalog,Date.now(),currentTransport);
      if(!box)return;
      if(!reserve.length){{
        box.style.display='block';
        box.innerHTML='<div class="card"><b>Пока нет подтверждённых рабочих прокси.</b></div>';
        return;
      }}
      box.style.display='block';
      box.innerHTML=reserve.map(item=>{{
        const link=buildProxyLink(item);
        return '<div class="card" data-working-reserve-row>'+
          '<div class="top"><div class="num">⭐</div><div class="host">'+item.server+':'+item.port+'</div><span class="status">✓ '+item.goodCount+'×</span></div>'+
          '<div class="meta">'+item.protocol.toUpperCase()+' · '+item.source+' · работал: '+ageLabel(item)+'</div>'+
          '<div class="actions"><a class="btn open" href="'+link+'">▶ Подключить</a><button class="btn good" data-confirm-id="'+item.id+'">✅ Подтвердить</button></div>'+
          '</div>';
      }}).join('');
      box.querySelectorAll('[data-confirm-id]').forEach(btn=>{{
        btn.addEventListener('click',()=>confirmWorking(btn.dataset.confirmId));
      }});
    }}

    function confirmWorking(id){{
      const candidate=candidates.find(x=>x.id===id);
      if(!candidate)return;
      feedback=recordFeedback(feedback,candidate,'good',new Date().toISOString());
      saveFeedback(localStorage,feedback);
      localStorage.setItem('proxy-rating-'+id,'good');
      showWorking();
    }}

    document.querySelectorAll('[data-transport]:not([disabled])').forEach(btn=>{{
      btn.addEventListener('click',()=>{{
        currentTransport=btn.dataset.transport;
        setActiveTransport(localStorage,currentTransport);
        renderBatch();
      }});
    }});

    document.querySelectorAll('[data-attempt-link]').forEach(link=>{{
      link.addEventListener('click',()=>{{
        const card=link.closest('[data-proxy-id]');
        if(card) markAttemptFromLink(card);
      }});
    }});

    window.markWorking=markWorking;
    window.rejectCurrentBatch=rejectCurrentBatch;
    window.showWorking=showWorking;
    window.confirmWorking=confirmWorking;
    renderBatch();
    </script></body></html>'''
    Path("index.html").write_text(page,encoding="utf-8")

if __name__=="__main__":main()
