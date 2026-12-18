import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "coletor"))
import coletar as c  # noqa: E402


def pagina(*blocos):
    scripts = "".join(f'<script type="application/ld+json">{json.dumps(b)}</script>' for b in blocos)
    return f"<html><head>{scripts}</head><body></body></html>"


LOJA = {"@context": "https://schema.org", "@type": ["GroceryStore", "LocalBusiness"], "name": "Jardim Itália - 82"}


def test_le_preco_da_pagina_do_comper():
    produto = {"@type": "Product", "name": "Lentilha Yoki 400g",
               "offers": {"price": "14.29", "availability": "https://schema.org/InStock"}}
    info = c.ler_pagina_comper(pagina(LOJA, produto))
    assert info == {"loja": "Jardim Itália - 82", "produto": "Lentilha Yoki 400g", "preco": 14.29, "disponivel": True}


def test_produto_esgotado_no_comper():
    produto = {"@type": "Product", "name": "Feijão", "offers": {"price": "9.15", "availability": "https://schema.org/OutOfStock"}}
    assert c.ler_pagina_comper(pagina(LOJA, produto))["disponivel"] is False


def test_produto_que_a_loja_nao_vende():
    # a página abre, mas sem o bloco Product
    info = c.ler_pagina_comper(pagina(LOJA))
    assert info["preco"] is None and info["disponivel"] is False and info["loja"] == "Jardim Itália - 82"


def test_json_ld_quebrado_e_ignorado():
    html = '<script type="application/ld+json">{quebrado</script>' + pagina(LOJA)
    assert c.ler_pagina_comper(html)["loja"] == "Jardim Itália - 82"


def test_sem_acento():
    assert c.sem_acento("Requeijão Vegano") == "requeijao vegano"


def test_robots_do_comper_bloqueia_busca_e_libera_produtos():
    nav = c.Navegador(intervalo=0)
    rp = c.urllib.robotparser.RobotFileParser()
    rp.parse("User-agent: *\nDisallow: /busca\nAllow: /produtos/".splitlines())
    nav._robots["https://www.comper.com.br"] = rp
    assert nav.permitido("https://www.comper.com.br/produtos/1/arroz")
    assert not nav.permitido("https://www.comper.com.br/busca/arroz")


def test_todos_os_produtos_do_comper_tem_caminho():
    produtos = c.ler_produtos()
    assert all(p.caminho for p in produtos if p.rede == "comper")


def test_cada_loja_tem_uma_rede_com_produtos():
    redes = {p.rede for p in c.ler_produtos()}
    assert all(m.rede in redes for m in c.ler_mercados())
