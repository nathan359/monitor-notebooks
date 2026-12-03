"""Monitor de preços de notebooks (OLX, Zoom, Buscapé, KaBuM, Pelando, Dell, Asus, Promobit, Lenovo, Acer).
Alerta no celular via ntfy.sh e na área de trabalho do Windows (notificação verde)."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

BASE = Path(__file__).parent
CONFIG = BASE / "config.json"
VISTOS = BASE / "vistos.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
VERDE, NORMAL = "\033[92m", "\033[0m"
os.system("")  # liga as cores no terminal do Windows


def preco_para_float(txt):
    if txt is None:
        return None
    if isinstance(txt, (int, float)):
        return float(txt)
    s = re.sub(r"[^\d,\.]", "", str(txt))
    s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parcelas_do_texto(texto, preco=None):
    """Acha parcelamento sem juros num texto. Retorna (nº de parcelas, valor da parcela) ou None.
    Ex.: "10x de R$ 289,90 sem juros", "em até 10x sem juros", "Ou 18x de R$ 388,83 | Total de R$ 6.999,00"."""
    t = (texto or "").replace("\xa0", " ")
    m = re.search(r"(\d{1,2})\s*x\s*(?:de\s*)?R\$\s*([\d\.]+,\d{2})", t, re.I)
    if m:
        n, valor = int(m.group(1)), preco_para_float(m.group(2))
        tot = re.search(r"total\s*(?:de)?\s*R\$\s*([\d\.]+,\d{2})", t, re.I)
        com_juros = re.search(r"com juros", t, re.I)
        sem_juros = re.search(r"sem juros", t, re.I) or (
            tot and abs(n * valor - preco_para_float(tot.group(1))) < n)
        if n > 1 and valor and sem_juros and not com_juros:
            return n, valor
    m = re.search(r"(\d{1,2})\s*x\s*sem juros\s*de\s*R\$\s*([\d\.]+,\d{2})", t, re.I)  # OLX: "3x sem juros de R$ 916,67"
    if m and int(m.group(1)) > 1:
        return int(m.group(1)), preco_para_float(m.group(2))
    m = re.search(r"(\d{1,2})\s*x\s*sem juros", t, re.I)
    if m and preco and int(m.group(1)) > 1:
        return int(m.group(1)), round(preco / int(m.group(1)), 2)
    return None


def com_parcelas(item, parcelas):
    if parcelas:
        item["parcelas"], item["valor_parcela"] = parcelas
    return item


# ---------------- Mercado Livre ----------------
def buscar_mercadolivre(termo):
    slug = quote(termo.replace(" ", "-"))
    url = f"https://lista.mercadolivre.com.br/{slug}_OrderId_PRICE_NoIndex_True"
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    if "account-verification" in r.url or "suspicious-traffic" in r.text[:2000]:
        raise RuntimeError("Mercado Livre bloqueou o acesso automático (pediu verificação)")
    soup = BeautifulSoup(r.text, "html.parser")
    itens = []
    for card in soup.select("li.ui-search-layout__item, div.poly-card"):
        a = card.select_one("a.poly-component__title, h3 a, a.ui-search-link")
        frac = card.select_one(".andes-money-amount__fraction")
        if not a or not frac:
            continue
        cents = card.select_one(".andes-money-amount__cents")
        preco = preco_para_float(frac.get_text()) or 0
        if cents:
            preco += int(re.sub(r"\D", "", cents.get_text()) or 0) / 100
        link = a.get("href", "").split("#")[0]
        itens.append({"fonte": "Mercado Livre", "titulo": a.get_text(strip=True),
                      "preco": preco, "link": link})
    return itens


# ---------------- OLX ----------------
_olx_pausa_ate = 0  # depois de um bloqueio (403), a OLX fica um tempo sem ser consultada


def buscar_olx(termo, cfg):
    global _olx_pausa_ate
    if time.time() < _olx_pausa_ate:
        falta = int((_olx_pausa_ate - time.time()) / 60)
        raise RuntimeError(f"pausada após bloqueio, volta em ~{falta} min")
    # olx_regiao vazio = Brasil todo
    regiao = cfg.get("olx_regiao", "").strip("/")
    caminho = f"informatica/notebooks/{regiao}" if regiao else "informatica/notebooks"
    url = f"https://www.olx.com.br/{caminho}?q={quote(termo)}&sp=1"
    if cfg.get("olx_so_garantia", True):
        url += "&opst=1"  # filtro "Pague online" = compra pela Garantia OLX
    r = requests.get(url, headers=HEADERS, timeout=20)
    if r.status_code == 403:
        horas = cfg.get("olx_pausa_horas_403", 3)
        _olx_pausa_ate = time.time() + horas * 3600
        raise RuntimeError(f"OLX bloqueou o acesso (403); pausando a OLX por {horas}h")
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    itens = []
    for card in soup.select("section.olx-adcard"):
        a = card.select_one("a.olx-adcard__link")
        preco = card.select_one(".olx-adcard__price")
        if not a or not preco:
            continue
        local = card.select_one(".olx-adcard__location")
        texto = card.get_text(" ", strip=True)
        extra = " [frete grátis]" if "Frete grátis" in texto else ""
        titulo = a.get("title") or a.get_text(strip=True)
        p = preco_para_float(preco.get_text())
        itens.append(com_parcelas({"fonte": f"OLX Garantia ({local.get_text(strip=True) if local else '?'})"
                                            if cfg.get("olx_so_garantia", True) else "OLX",
                                   "titulo": titulo + extra, "preco": p,
                                   "link": a.get("href", "")}, parcelas_do_texto(texto, p)))
    return itens


def _next_data(url):
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    tag = BeautifulSoup(r.text, "html.parser").find("script", id="__NEXT_DATA__")
    if not tag:
        raise RuntimeError("página sem dados (layout mudou?)")
    return json.loads(tag.string)


# ---------------- Zoom (comparador: Mercado Livre, Amazon, Magalu, Americanas...) ----------------
def _buscar_comparador(site, nome, termo):
    """Zoom e Buscapé são do mesmo grupo e usam a mesma página."""
    d = _next_data(f"https://www.{site}/search?q={quote(termo)}")
    itens = []
    for h in d["props"]["initialReduxState"]["hits"]["hits"]:
        if not h.get("price") or not h.get("url"):
            continue
        loja = (h.get("bestOffer") or {}).get("merchantName", "?")
        preco = float(h["price"])
        inst = h.get("installments") or {}
        parc = None
        if (inst.get("amount_months") or 0) > 1 and inst.get("price"):
            parc = (int(inst["amount_months"]), float(inst["price"]))
        itens.append({"fonte": f"{nome} ({loja})", "titulo": h["name"], "preco": preco,
                      "parcelas": parc[0] if parc else None, "valor_parcela": parc[1] if parc else None,
                      "link": f"https://www.{site}" + h["url"],
                      # mesma oferta no Zoom e no Buscapé tem a mesma chave: avisa só uma vez
                      "chave": f"comparador|{h['name'].strip().lower()}|{loja.lower()}|{round(preco)}"})
    return itens


def buscar_zoom(termo, cfg):
    return _buscar_comparador("zoom.com.br", "Zoom", termo)


def buscar_buscape(termo, cfg):
    return _buscar_comparador("buscape.com.br", "Buscapé", termo)


# ---------------- KaBuM ----------------
def buscar_kabum(termo, cfg):
    slug = quote(termo.replace(" ", "-"))
    d = _next_data(f"https://www.kabum.com.br/busca/{slug}")
    itens = []
    for p in d["props"]["pageProps"]["data"]["catalogServer"]["data"]:
        if not p.get("available"):
            continue
        preco = p.get("priceWithDiscount") or p.get("price")
        if not preco:
            continue
        # "maxInstallment": "10x de R$ 562,90" (no KaBuM o parcelado é sem juros)
        itens.append(com_parcelas({"fonte": "KaBuM", "titulo": p["name"], "preco": float(preco),
                                   "link": f"https://www.kabum.com.br/produto/{p['code']}/{p.get('friendlyName', '')}"},
                                  parcelas_do_texto(f"{p.get('maxInstallment') or ''} sem juros")))
    return itens


# ---------------- Pelando (promoções da comunidade: Mercado Livre, Amazon, Shopee...) ----------------
def _astro(v):
    """Desfaz a serialização das 'ilhas' Astro: [0, valor], [1, [lista]]..."""
    if isinstance(v, list) and len(v) == 2 and isinstance(v[0], int):
        tipo, x = v
        if tipo == 1:
            return [_astro(i) for i in x]
        return _astro(x) if isinstance(x, dict) else x
    if isinstance(v, dict):
        return {k: _astro(x) for k, x in v.items()}
    return v


def buscar_pelando(termo, cfg):
    # desde nov/2026 o preço não vem mais no HTML do card: os dados ficam num JSON
    # ("initialData") dentro da ilha <astro-island> da busca
    from datetime import datetime, timezone
    slug = quote(termo.replace(" ", "-"))
    r = requests.get(f"https://www.pelando.com.br/busca/{slug}", headers=HEADERS, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    ilha = next((x for x in soup.find_all("astro-island") if "initialData" in (x.get("props") or "")), None)
    if ilha is None:
        raise RuntimeError("busca sem dados (layout do Pelando mudou?)")
    dados = _astro(json.loads(ilha["props"]))
    deals = ((dados.get("initialData") or {}).get("deals") or {}).get("deals") or []
    itens = []
    for d in deals:
        if d.get("status") != "active" or not d.get("price") or not d.get("slug"):
            continue  # expirada ou sem preço
        try:
            criada = datetime.fromisoformat(d["createdAt"].replace("Z", "+00:00"))
            if (datetime.now(timezone.utc) - criada).days > cfg.get("pelando_dias_max", 7):
                continue
        except (KeyError, ValueError, AttributeError):
            pass
        loja = (d.get("store") or {}).get("name", "?")
        itens.append(com_parcelas({"fonte": f"Pelando ({loja})", "titulo": d.get("title", ""),
                                   "preco": float(d["price"]),
                                   "link": f"https://www.pelando.com.br/d/{d['slug']}"},
                                  parcelas_do_texto(d.get("title", ""), float(d["price"]))))
    return itens


def validar_pelando(item, cfg):
    """Abre a página da promoção: o card da busca nem sempre mostra que expirou.
    Retorna None se está ok, ou o motivo para descartar."""
    from datetime import datetime, timezone
    r = requests.get(item["link"], headers=HEADERS, timeout=20)
    r.raise_for_status()
    t = r.text.replace("&quot;", '"')
    if re.search(r'"status":\[0,"expired"\]', t) or "Essa promoção expirou" in t:
        return "promoção expirada"
    m = re.search(r'"createdAt":\[0,"(\d{4}-\d{2}-\d{2}T[\d:\.]+)Z?"\]', t)
    if m:
        criada = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc)
        dias = (datetime.now(timezone.utc) - criada).days
        if dias > cfg.get("pelando_dias_max", 7):
            return f"promoção antiga ({dias} dias)"
    preco_real = re.search(r'"price":\[0,([\d\.]+)\]', t)
    if preco_real:
        item["preco"] = float(preco_real.group(1))  # preço atual da página, não o do título
    return None


# ---------------- Dell (loja oficial) ----------------
def buscar_dell(termo, cfg):
    r = requests.get(f"https://www.dell.com/pt-br/shop/search/{quote(termo)}", headers=HEADERS, timeout=25)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    itens = []
    for card in soup.select("article.ps-stack"):
        a = card.select_one("h3.ps-title a")
        precos = [preco_para_float(p.get_text()) for p in card.select(".ps-dell-price")]
        precos = [p for p in precos if p]
        if not a or not precos:
            continue
        link = a.get("href", "")
        if link.startswith("//"):
            link = "https:" + link
        elif link.startswith("/"):
            link = "https://www.dell.com" + link
        # o título da Dell é curto; junta a descrição (processador, vídeo) para os filtros
        desc = card.get_text(" ", strip=True)[:400]
        itens.append({"fonte": "Dell", "titulo": f"{a.get_text(strip=True)} - {desc}",
                      "preco": min(precos), "link": link})
    return itens


# ---------------- Asus (loja oficial) ----------------
def buscar_asus(termo, cfg):
    r = requests.get(f"https://br.store.asus.com/catalogsearch/result/?q={quote(termo)}",
                     headers=HEADERS, timeout=25)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    itens = []
    for card in soup.select(".product-item"):
        a = card.select_one("a.product-item-link")
        p = card.select_one("[data-price-amount]")
        if not a or not p:
            continue
        inst = card.select_one(".price-management-installments")  # "Ou 18x de R$ 388,83 | Total de R$ 6.999,00"
        itens.append(com_parcelas({"fonte": "Asus", "titulo": a.get_text(strip=True),
                                   "preco": float(p["data-price-amount"]), "link": a.get("href", "")},
                                  parcelas_do_texto(inst.get_text(" ", strip=True) if inst else "")))
    return itens


HEADERS_JSON = dict(HEADERS, Accept="application/json, text/plain, */*")


# ---------------- Promobit (promoções da comunidade: Magalu, Amazon, Mercado Livre...) ----------------
def buscar_promobit(termo, cfg):
    from datetime import datetime, timezone
    r = requests.get("https://api.promobit.com.br/search", params={"q": termo},
                     headers=dict(HEADERS_JSON, Origin="https://www.promobit.com.br",
                                  Referer="https://www.promobit.com.br/"), timeout=20)
    r.raise_for_status()
    itens = []
    for o in r.json().get("active_offers", []):
        if not o.get("offer_price") or not o.get("offer_slug"):
            continue
        # ignora promoção antiga (mesmo limite de dias do Pelando)
        try:
            pub = datetime.strptime(o["offer_published"], "%Y-%m-%dT%H:%M:%S%z")
            if (datetime.now(timezone.utc) - pub).days > cfg.get("pelando_dias_max", 7):
                continue
        except (KeyError, ValueError):
            pass
        titulo = o.get("offer_title", "")
        if o.get("offer_coupon"):
            titulo += f" (cupom {o['offer_coupon']})"
        itens.append(com_parcelas({"fonte": f"Promobit ({o.get('store_name', '?')})", "titulo": titulo,
                                   "preco": float(o["offer_price"]),
                                   "link": f"https://www.promobit.com.br/oferta/{o['offer_slug']}/"},
                                  parcelas_do_texto(titulo, float(o["offer_price"]))))
    return itens


# ---------------- Lenovo (loja oficial) ----------------
def buscar_lenovo(termo, cfg):
    r = requests.get("https://openapi.lenovo.com/br/pt/ofp/search/global/cache/products/get/_tsc",
                     params={"text": termo, "rows": 40, "sort": "Recommended",
                             "contentNum": 0, "productNum": 4},
                     headers=dict(HEADERS_JSON, Origin="https://www.lenovo.com",
                                  Referer="https://www.lenovo.com/br/pt/"), timeout=25)
    r.raise_for_status()
    itens = []
    for grupo in (r.json().get("data") or {}).get("data", []):
        for p in grupo.get("products") or []:
            if p.get("marketingStatus") != "Available" or not p.get("purchaseFlag", True):
                continue
            try:
                preco = float(p.get("finalPrice") or 0)  # vem como "4334.99" (ponto decimal)
            except ValueError:
                continue
            if not preco or not p.get("url"):
                continue
            # o nome é abreviado ("LOQ 15IRX9/i5/8G/512G/3050"); o summary tem a ficha completa
            titulo = f"{p.get('summary') or ''} - {p.get('productName', '')}".strip(" -")
            parc = None
            try:  # ex.: 12x de R$ 308,43 (sem juros no cartão)
                if int(p.get("paymentInstallment") or 0) > 1:
                    parc = (int(p["paymentInstallment"]), float(p["paymentPricePerInstallment"]))
            except (TypeError, ValueError):
                pass
            itens.append(com_parcelas({"fonte": "Lenovo", "titulo": titulo, "preco": preco,
                                       "link": "https://www.lenovo.com/br/pt" + p["url"]}, parc))
    return itens


# ---------------- Acer (loja oficial, plataforma VTEX) ----------------
def buscar_acer(termo, cfg):
    # a VTEX não aceita "+" no lugar do espaço: monta a URL com %20
    r = requests.get("https://br-store.acer.com/api/catalog_system/pub/products/search/"
                     f"?ft={quote(termo)}&_from=0&_to=49", headers=HEADERS_JSON, timeout=25)
    if r.status_code not in (200, 206):
        r.raise_for_status()
    itens = []
    for p in r.json():
        for sku in p.get("items", []):
            oferta = (sku.get("sellers") or [{}])[0].get("commertialOffer", {})
            if not oferta.get("AvailableQuantity") or not oferta.get("Price"):
                continue
            # maior nº de parcelas com juros zero
            sem_juros = [i for i in oferta.get("Installments") or []
                         if not i.get("InterestRate") and i.get("NumberOfInstallments", 0) > 1]
            parc = None
            if sem_juros:
                i = max(sem_juros, key=lambda i: i["NumberOfInstallments"])
                parc = (i["NumberOfInstallments"], float(i["Value"]))
            itens.append(com_parcelas({"fonte": "Acer", "titulo": sku.get("nameComplete") or p.get("productName", ""),
                                       "preco": float(oferta["Price"]), "link": p.get("link", "")}, parc))
            break
    return itens


# Fora: Mercado Livre, Magalu, Casas Bahia, Pichau, Shopee (bloqueiam acesso automático);
# Terabyte e Americanas (carregam produtos só com JavaScript). ML/Shopee/Amazon chegam via Pelando e Zoom.
FONTES = [buscar_olx, buscar_zoom, buscar_buscape, buscar_kabum, buscar_pelando, buscar_dell, buscar_asus,
          buscar_promobit, buscar_lenovo, buscar_acer]

# Divisão de trabalho para não receber alerta repetido:
# - nuvem (GitHub Actions): as fontes que aceitam acesso de servidores, 24h por dia
# - PC: as que bloqueiam servidores (OLX, Pelando, Dell), quando o PC está ligado
FONTES_NUVEM = {"buscar_zoom", "buscar_buscape", "buscar_kabum", "buscar_asus",
                "buscar_promobit", "buscar_lenovo", "buscar_acer"}
if os.environ.get("GITHUB_ACTIONS"):
    FONTES = [f for f in FONTES if f.__name__ in FONTES_NUVEM]
elif "--todas-fontes" not in sys.argv:
    FONTES = [f for f in FONTES if f.__name__ not in FONTES_NUVEM]


# ---------------- Alerta ----------------
def alertar(topico, item):
    preco_br = f"{item['preco']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    msg = f"R$ {preco_br} - {item['titulo']}"
    if item.get("valor_parcela"):
        parc_br = f"{item['valor_parcela']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        msg = f"{item['parcelas']}x de R$ {parc_br} sem juros | " + msg
    try:
        requests.post(
            f"https://ntfy.sh/{topico}",
            data=msg.encode("utf-8"),
            headers={
                "Title": f"Notebook na faixa: {item['fonte']}".encode("utf-8"),
                "Click": item["link"],
                "Tags": "green_circle,computer,moneybag",
                "Priority": "high",
            },
            timeout=15,
        )
    except requests.RequestException as e:
        print("  ! falha ao enviar alerta:", e)
    notificar_windows(f"✅ Achou! {item['fonte']}", msg, item["link"])


# ---------------- Notificação na área de trabalho (Windows) ----------------
ICONE_VERDE = BASE / "verde.png"


def _criar_icone_verde():
    """Gera um círculo verde 96x96 em PNG, sem precisar de bibliotecas extras."""
    import struct
    import zlib
    n = 96
    linhas = b""
    for y in range(n):
        linha = b"\x00"
        for x in range(n):
            dentro = (x - n / 2 + .5) ** 2 + (y - n / 2 + .5) ** 2 <= (n / 2 - 2) ** 2
            linha += bytes((34, 197, 94, 255)) if dentro else bytes((0, 0, 0, 0))
        linhas += linha

    def bloco(tipo, dados):
        c = tipo + dados
        return struct.pack(">I", len(dados)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
           + bloco(b"IDAT", zlib.compress(linhas)) + bloco(b"IEND", b""))
    ICONE_VERDE.write_bytes(png)


_PS_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
function E($s) { [System.Security.SecurityElement]::Escape($s) }
$xml = @"
<toast activationType="protocol" launch="$(E $env:T_LINK)" scenario="reminder">
  <visual><binding template="ToastGeneric">
    <text>$(E $env:T_TITULO)</text>
    <text>$(E $env:T_MSG)</text>
    <image placement="appLogoOverride" hint-crop="circle" src="$(E $env:T_ICONE)"/>
  </binding></visual>
  <actions><action content="Abrir anúncio" activationType="protocol" arguments="$(E $env:T_LINK)"/></actions>
  <audio src="ms-winsoundevent:Notification.Default"/>
</toast>
"@
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($xml)
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($doc))
"""


def notificar_windows(titulo, msg, link):
    if os.name != "nt":
        return
    try:
        if not ICONE_VERDE.exists():
            _criar_icone_verde()
        env = dict(os.environ, T_TITULO=titulo, T_MSG=msg, T_LINK=link,
                   T_ICONE=ICONE_VERDE.resolve().as_uri())
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_TOAST],
                       env=env, timeout=30, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        print("  ! falha na notificação do Windows:", e)


def carregar_vistos():
    """{link: menor preço já avisado}. Aceita o formato antigo (lista de links)."""
    if VISTOS.exists():
        dados = json.loads(VISTOS.read_text(encoding="utf-8"))
        if isinstance(dados, list):
            return {link: float("inf") for link in dados}
        return dados
    return {}


def salvar_vistos(vistos):
    """Junta com o que está no disco (fica o menor preço de cada anúncio) e grava.
    Assim, se outra execução gravou o arquivo no meio tempo, nada se perde
    e um anúncio já avisado não volta a ser avisado."""
    try:
        no_disco = carregar_vistos()
    except (OSError, ValueError):
        no_disco = {}
    for k, v in no_disco.items():
        if k not in vistos or v < vistos[k]:
            vistos[k] = v
    tmp = VISTOS.with_suffix(".tmp")
    tmp.write_text(json.dumps(vistos, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, VISTOS)


_trava = None


def so_uma_instancia():
    """Impede duas execuções ao mesmo tempo (uma sobrescrevia o vistos.json da outra)."""
    global _trava
    import socket
    _trava = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _trava.bind(("127.0.0.1", 47653))
        return True
    except OSError:
        return False


def rodada(cfg, vistos, alertar_agora=True):
    for busca in cfg["buscas"]:
        salvar_vistos(vistos)  # recarrega o que outras execuções já avisaram
        termo = busca["termo"]
        pmax = busca["preco_maximo"]
        pmin = busca.get("preco_minimo", 0)
        excl = [p.lower() for p in busca.get("palavras_excluidas", []) + cfg.get("excluir_sempre", [])]
        # cada item da lista precisa aparecer no título; "a|b" = basta um dos dois
        obrig = [[x.strip().lower() for x in o.split("|")] for o in busca.get("palavras_obrigatorias", [])]
        print(f"\n== {busca.get('nome', termo)} (R$ {pmin} a R$ {pmax}; usado até R$ {busca.get('preco_maximo_usado', pmax)})")
        for fonte in FONTES:
            try:
                itens = fonte(termo, cfg)
            except Exception as e:
                print(f"  {fonte.__name__}: erro {e}")
                continue
            achados = 0
            for it in itens:
                p, t = it["preco"], it["titulo"].lower()
                # usado (OLX) tem teto próprio, mais baixo que o de loja
                teto = busca.get("preco_maximo_usado", pmax) if it["fonte"].startswith("OLX") else pmax
                if not p or not (pmin <= p <= teto):
                    continue
                if any(x in t for x in excl):
                    continue
                if not all(any(x in t for x in grupo) for grupo in obrig):
                    continue
                # modo "só sem juros": precisa ter parcelamento sem juros com parcela que caiba no bolso
                if cfg.get("so_sem_juros") and not (
                        it.get("valor_parcela") and it["valor_parcela"] <= cfg.get("parcela_maxima", float("inf"))
                        and (it.get("parcelas") or 0) <= cfg.get("parcelas_maximas", 99)):
                    continue
                anterior = vistos.get(it["link"])
                if it.get("chave"):
                    if anterior is None:
                        anterior = vistos.get(it["chave"])  # já avisado por outro comparador
                    else:
                        vistos.setdefault(it["chave"], anterior)  # registra ofertas antigas do Zoom
                # avisa se é novo, ou se o preço caiu de novo (mais de 2%)
                if anterior is not None and p >= anterior * 0.98:
                    continue
                if it.get("validar"):
                    try:
                        motivo_fora = it["validar"](it, cfg)
                    except Exception as e:
                        motivo_fora = f"não deu para conferir ({e})"
                    if motivo_fora:
                        print(f"  descartado {it['fonte']}: {motivo_fora} | {it['titulo'][:60]}")
                        if "não deu" not in motivo_fora:
                            vistos[it["link"]] = 0  # nunca mais avisa este
                        continue
                    p = it["preco"]
                    if not (pmin <= p <= teto):
                        continue
                vistos[it["link"]] = p
                if it.get("chave"):
                    vistos[it["chave"]] = p
                salvar_vistos(vistos)  # grava na hora: se cair no meio, não repete o aviso
                achados += 1
                parc_txt = f" [{it['parcelas']}x R$ {it['valor_parcela']:.2f}]" if it.get("valor_parcela") else ""
                motivo = "novo" if anterior is None or anterior == float("inf") else f"baixou de R$ {anterior:.2f}"
                linha = f"  {'ALERTA' if alertar_agora else 'já existia'} {it['fonte']}: R$ {p:.2f} ({motivo}){parc_txt} | {it['titulo'][:60]}"
                print(f"{VERDE}{linha}{NORMAL}" if alertar_agora and sys.stdout.isatty() else linha)
                if alertar_agora:
                    alertar(cfg["ntfy_topic"], it)
            print(f"  {fonte.__name__}: {len(itens)} anúncios lidos, {achados} novos/baixaram no preço")
    salvar_vistos(vistos)


def main():
    if sys.stdout is None:  # rodando pelo agendador (pythonw, sem janela): grava em monitor.log
        log = open(BASE / "monitor.log", "a", encoding="utf-8")
        sys.stdout = sys.stderr = log
        print(f"\n######## {time.strftime('%d/%m/%Y %H:%M')}")
    if not os.environ.get("GITHUB_ACTIONS") and not so_uma_instancia():
        print("Outro monitor já está rodando neste PC; esta execução foi pulada.")
        return
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    primeira = not VISTOS.exists() and "--alertar-tudo" not in sys.argv
    vistos = carregar_vistos()
    uma_vez = "--uma-vez" in sys.argv
    if primeira:
        print("Primeira execução: registrando anúncios atuais sem alertar "
              "(use --alertar-tudo para receber todos).")
    while True:
        rodada(cfg, vistos, alertar_agora=not primeira)
        primeira = False
        if uma_vez:
            break
        print(f"\nPróxima verificação em {cfg['intervalo_minutos']} min...")
        time.sleep(cfg["intervalo_minutos"] * 60)


if __name__ == "__main__":
    main()
