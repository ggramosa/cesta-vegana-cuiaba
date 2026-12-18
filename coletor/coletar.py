# Coleta semanal de preços nas lojas de config/mercados.csv (Comper e Atacadão, em Cuiabá e Brasília).
# Rodar com: python coletor/coletar.py
#
# Regras que sigo:
# - antes de cada página, confiro o robots.txt do site
# - nada de busca no Comper (o robots.txt bloqueia /busca): uso o link fixo de cada produto
# - uma página por vez, com alguns segundos de intervalo
from __future__ import annotations

import csv
import json
import re
import sys
import time
import unicodedata
import urllib.robotparser
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import requests

RAIZ = Path(__file__).resolve().parents[1]
CONFIG = RAIZ / "config"
RAW = RAIZ / "data" / "raw"
ARQ_PRECOS = RAW / "precos.csv"
ARQ_MONITOR = RAW / "veganos_industrializados.csv"

USER_AGENT = "cesta-vegana-cuiaba/1.0 (projeto de estudo; +https://github.com/ggramosa/cesta-vegana-cuiaba)"
INTERVALO = 3.0  # segundos entre uma página e outra

COMPER = "https://www.comper.com.br"
ATACADAO = "https://www.atacadao.com.br"

CAMPOS_PRECO = ["data", "mercado", "loja", "item", "produto_id", "produto", "preco", "disponivel", "quantidade"]
CAMPOS_MONITOR = ["data", "mercado", "produto_buscado", "encontrados", "exemplo"]

# Veganos industrializados que não entram na cesta porque quase nunca aparecem nas lojas online.
# Toda semana confiro se apareceram.
VEGANOS_INDUSTRIALIZADOS = {
    "Tofu": ["tofu"],
    "Proteína de soja": ["proteina texturizada", "soja texturizada", "proteina de soja"],
    "Queijo vegano": ["queijo vegano", "queijo vegetal", "queijo plant"],
    "Iogurte vegetal": ["iogurte vegetal", "iogurte vegano", "iogurte de coco vegano"],
    "Requeijão vegano": ["requeijao vegano", "requeijao vegetal"],
    "Hambúrguer vegetal": ["hamburguer vegetal", "hamburguer vegano", "burger vegetal", "futuro burger", "incrivel burger"],
    "Salsicha vegana": ["salsicha vegana", "salsicha vegetal"],
    "Margarina vegana": ["margarina vegana", "creme vegetal vegano"],
}


@dataclass
class Produto:
    item: str
    rede: str
    produto_id: str
    caminho: str
    quantidade: float


@dataclass
class Mercado:
    mercado: str   # id da loja nos dados, ex.: atacadao_asa_norte
    rede: str      # comper ou atacadao
    cidade: str
    loja: str      # nome da loja como o site mostra
    codigo: str    # id da loja no Comper, ou do vendedor no Atacadão
    cep: str


def sem_acento(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", texto.lower()).strip()


def ler_produtos(caminho: Path = CONFIG / "produtos.csv") -> list[Produto]:
    with caminho.open(encoding="utf-8") as f:
        return [
            Produto(l["item"], l["rede"], l["produto_id"], l["caminho"], float(l["quantidade"]))
            for l in csv.DictReader(f)
        ]


def ler_mercados(caminho: Path = CONFIG / "mercados.csv") -> list[Mercado]:
    with caminho.open(encoding="utf-8") as f:
        return [Mercado(**l) for l in csv.DictReader(f)]


class Navegador:
    """Sessão HTTP que respeita o robots.txt e espera entre as páginas."""

    def __init__(self, intervalo: float = INTERVALO):
        self.sessao = requests.Session()
        self.sessao.headers["User-Agent"] = USER_AGENT
        self.intervalo = intervalo
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._ultimo = 0.0

    def permitido(self, url: str) -> bool:
        base = "{0.scheme}://{0.netloc}".format(urlparse(url))
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            resp = self.sessao.get(base + "/robots.txt", timeout=30)
            rp.parse(resp.text.splitlines() if resp.ok else [])
            self._robots[base] = rp
        return self._robots[base].can_fetch(USER_AGENT, url)

    def _esperar(self) -> None:
        falta = self.intervalo - (time.monotonic() - self._ultimo)
        if falta > 0:
            time.sleep(falta)
        self._ultimo = time.monotonic()

    def get(self, url: str, **kw) -> requests.Response:
        if not self.permitido(url):
            raise PermissionError(f"robots.txt não permite {url}")
        self._esperar()
        resp = self.sessao.get(url, timeout=30, **kw)
        resp.raise_for_status()
        return resp

    def post(self, url: str, **kw) -> requests.Response:
        if not self.permitido(url):
            raise PermissionError(f"robots.txt não permite {url}")
        self._esperar()
        resp = self.sessao.post(url, timeout=30, **kw)
        resp.raise_for_status()
        return resp


# ---------- Comper ----------

def ler_json_ld(html: str) -> list[dict]:
    blocos = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, flags=re.S)
    saida = []
    for bloco in blocos:
        try:
            saida.append(json.loads(bloco))
        except json.JSONDecodeError:
            continue
    return saida


def ler_pagina_comper(html: str) -> dict:
    """Tira loja, nome, preço e disponibilidade do JSON-LD da página do produto."""
    dados = ler_json_ld(html)
    loja = next((d.get("name") for d in dados if "GroceryStore" in (d.get("@type") or [])), None)
    produto = next((d for d in dados if d.get("@type") == "Product"), None)
    if produto is None:
        # a página abre, mas o produto não é vendido nessa loja
        return {"loja": loja, "produto": "", "preco": None, "disponivel": False}
    oferta = produto["offers"]
    return {
        "loja": loja,
        "produto": produto["name"],
        "preco": float(oferta["price"]),
        "disponivel": oferta.get("availability", "").endswith("InStock"),
    }


def coletar_comper(nav: Navegador, mercado: Mercado, produtos: list[Produto], hoje: str) -> list[dict]:
    cookie = json.dumps({"id": mercado.codigo, "userSelected": True}, separators=(",", ":"))
    nav.sessao.cookies.set("st_335", cookie, domain="www.comper.com.br")
    linhas = []
    for p in produtos:
        html = nav.get(f"{COMPER}/produtos/{p.produto_id}/{p.caminho}").text
        info = ler_pagina_comper(html)
        if info["loja"] != mercado.loja:
            raise RuntimeError(f"O Comper mostrou a loja {info['loja']!r} em vez de {mercado.loja!r}")
        linhas.append({
            "data": hoje, "mercado": mercado.mercado, "loja": mercado.loja, "item": p.item,
            "produto_id": p.produto_id, "produto": info["produto"], "preco": info["preco"],
            "disponivel": int(info["disponivel"]), "quantidade": p.quantidade,
        })
    return linhas


def monitorar_comper(nav: Navegador, mercado: Mercado, hoje: str) -> list[dict]:
    """Procura os veganos industrializados no sitemap (o robots.txt bloqueia a busca do site)."""
    sitemap = nav.get(f"{COMPER}/sitemap.xml").text
    caminhos = re.findall(r"<loc>https://comper\.com\.br/produtos/(\d+/[^<]+)</loc>", sitemap)
    linhas = []
    for nome, termos in VEGANOS_INDUSTRIALIZADOS.items():
        candidatos = [c for c in caminhos if any(t.replace(" ", "-") in c for t in termos)]
        encontrados = []
        for caminho in candidatos[:5]:
            info = ler_pagina_comper(nav.get(f"{COMPER}/produtos/{caminho}").text)
            if info["disponivel"]:
                encontrados.append(info["produto"])
        linhas.append({"data": hoje, "mercado": mercado.mercado, "produto_buscado": nome,
                       "encontrados": len(encontrados), "exemplo": encontrados[0] if encontrados else ""})
    return linhas


# ---------- Atacadão ----------

def simular_atacadao(nav: Navegador, mercado: Mercado, skus: list[str]) -> dict[str, dict]:
    """Pergunta à loja o preço de 1 unidade de cada produto (a mesma conta do carrinho do site).
    Em produto vendido a quilo, 1 unidade é a fração que o site usa (0,15 kg) e o produtos.csv já diz isso."""
    corpo = {
        "items": [{"id": s, "quantity": 1, "seller": mercado.codigo} for s in skus],
        "country": "BRA",
        "postalCode": mercado.cep,
    }
    resp = nav.post(f"{ATACADAO}/api/checkout/pub/orderForms/simulation?sc=1", json=corpo).json()
    return {
        i["id"]: {"preco": (i.get("sellingPrice") or 0) / 100, "disponivel": i.get("availability") == "available"}
        for i in resp.get("items", [])
    }


def nomes_atacadao(nav: Navegador, skus: list[str]) -> dict[str, str]:
    nomes = {}
    for i in range(0, len(skus), 20):
        filtro = "&".join(f"fq=skuId:{s}" for s in skus[i:i + 20])
        url = f"{ATACADAO}/api/catalog_system/pub/products/search?{filtro}&_from=0&_to=49"
        for produto in nav.get(url).json():
            for sku in produto["items"]:
                nomes[sku["itemId"]] = produto["productName"]
    return nomes


def coletar_atacadao(nav: Navegador, mercado: Mercado, produtos: list[Produto], hoje: str) -> list[dict]:
    skus = [p.produto_id for p in produtos]
    precos = simular_atacadao(nav, mercado, skus)
    nomes = nomes_atacadao(nav, skus)
    linhas = []
    for p in produtos:
        info = precos.get(p.produto_id, {"preco": 0, "disponivel": False})
        linhas.append({
            "data": hoje, "mercado": mercado.mercado, "loja": mercado.loja, "item": p.item,
            "produto_id": p.produto_id, "produto": nomes.get(p.produto_id, ""),
            "preco": info["preco"] if info["disponivel"] else None,
            "disponivel": int(info["disponivel"]), "quantidade": p.quantidade,
        })
    return linhas


def monitorar_atacadao(nav: Navegador, mercado: Mercado, hoje: str) -> list[dict]:
    linhas = []
    for nome, termos in VEGANOS_INDUSTRIALIZADOS.items():
        achados: dict[str, str] = {}
        for termo in termos:
            url = (f"{ATACADAO}/api/io/_v/api/intelligent-search/product_search/"
                   f"?query={requests.utils.quote(termo)}&count=10&locale=pt-BR")
            for produto in nav.get(url).json().get("products", []):
                # a busca devolve qualquer coisa parecida: só conto o que tem o termo no nome
                if any(t in sem_acento(produto["productName"]) for t in termos):
                    achados[produto["items"][0]["itemId"]] = produto["productName"]
        disponiveis = []
        if achados:
            precos = simular_atacadao(nav, mercado, list(achados))
            disponiveis = [achados[s] for s, i in precos.items() if i["disponivel"]]
        linhas.append({"data": hoje, "mercado": mercado.mercado, "produto_buscado": nome,
                       "encontrados": len(disponiveis), "exemplo": disponiveis[0] if disponiveis else ""})
    return linhas


# ---------- gravação ----------

def ja_coletado(arquivo: Path, hoje: str, mercado: str) -> bool:
    if not arquivo.exists():
        return False
    with arquivo.open(encoding="utf-8") as f:
        return any(l["data"] == hoje and l["mercado"] == mercado for l in csv.DictReader(f))


def acrescentar(arquivo: Path, campos: list[str], linhas: list[dict]) -> None:
    novo = not arquivo.exists()
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with arquivo.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        if novo:
            w.writeheader()
        w.writerows(linhas)


def main() -> int:
    # --teste: coleta, mostra o resumo e não grava nada
    teste = "--teste" in sys.argv
    hoje = date.today().isoformat()
    produtos = ler_produtos()
    mercados = ler_mercados()
    funcoes = {"comper": (coletar_comper, monitorar_comper), "atacadao": (coletar_atacadao, monitorar_atacadao)}
    nav = Navegador()
    falhas = 0
    for m in mercados:
        if not teste and ja_coletado(ARQ_PRECOS, hoje, m.mercado):
            print(f"{m.mercado}: já coletado hoje")
            continue
        coletar, monitorar = funcoes[m.rede]
        try:
            linhas = coletar(nav, m, [p for p in produtos if p.rede == m.rede], hoje)
            monitor = monitorar(nav, m, hoje)
        except Exception as erro:  # uma loja fora do ar (ou que bloqueia o GitHub) não impede as outras
            print(f"{m.mercado}: falhou ({erro})", file=sys.stderr)
            falhas += 1
            continue
        if not teste:
            acrescentar(ARQ_PRECOS, CAMPOS_PRECO, linhas)
            acrescentar(ARQ_MONITOR, CAMPOS_MONITOR, monitor)
        print(f"{m.mercado}: {sum(l['disponivel'] for l in linhas)} de {len(linhas)} produtos à venda")
    return 1 if falhas == len(mercados) else 0


if __name__ == "__main__":
    sys.exit(main())
