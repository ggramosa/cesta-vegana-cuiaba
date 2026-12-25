import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "etl"))
import pipeline as pl  # noqa: E402


PRIMEIRA = "2026-12-18"
SEGUNDA = "2026-12-21"


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    """Duas semanas de dados fixos, para os testes não dependerem do preço da semana:
    a primeira coleta de verdade e uma segunda inventada, sem o Comper e com tudo 10% mais caro."""
    pasta = tmp_path_factory.mktemp("raw")
    for nome in ("precos.csv", "veganos_industrializados.csv"):
        df = pd.read_csv(pl.RAW / nome, dtype={"produto_id": str}, keep_default_na=nome == "precos.csv")
        primeira = df[df["data"] == PRIMEIRA]
        segunda = primeira[primeira["mercado"] != "comper_cuiaba"].assign(data=SEGUNDA)
        if "preco" in segunda:
            segunda["preco"] = segunda["preco"] * 1.1
        pd.concat([primeira, segunda]).to_csv(pasta / nome, index=False)
    return pasta


@pytest.fixture(scope="module")
def saidas(raw, tmp_path_factory):
    con = pl.conectar(":memory:")
    pl.carregar(con, raw)
    yield pl.exportar(con, tmp_path_factory.mktemp("processed"))
    con.close()


def test_cada_par_tem_um_item_comum_e_um_vegano():
    itens = pl.ler_itens()
    for _, grupo in itens.dropna(subset=["par"]).groupby("par"):
        assert sorted(grupo["cesta"]) == ["comum", "vegana"]


def test_validacao_recusa_par_sem_vegano(tmp_path):
    itens = pd.read_csv(pl.CONFIG / "itens.csv")
    caminho = tmp_path / "itens.csv"
    itens[itens["item"] != "lentilha"].to_csv(caminho, index=False)
    with pytest.raises(AssertionError):
        pl.ler_itens(caminho)


def test_validacao_recusa_quantidade_errada(tmp_path):
    # arroz de 5 kg cadastrado como 0,005 kg daria R$ 5.000 o quilo
    precos = pd.read_csv(pl.RAW / "precos.csv", dtype={"produto_id": str})
    precos.loc[precos["item"] == "arroz", "quantidade"] = 0.005
    caminho = tmp_path / "precos.csv"
    precos.to_csv(caminho, index=False)
    with pytest.raises(AssertionError):
        pl.ler_precos(pl.ler_itens(), pl.ler_mercados(), caminho)


def test_vegano_entra_com_a_mesma_proteina(saidas):
    con = pl.conectar(":memory:")
    pl.carregar(con)
    q = pd.read_sql("SELECT item, qtd_mes FROM v_quantidades", con).set_index("item")["qtd_mes"]
    itens = pl.ler_itens().set_index("item")
    proteina_carne = itens.loc["carne_moida", "qtd_mes"] * itens.loc["carne_moida", "proteina_100g"]
    proteina_lentilha = q["lentilha"] * itens.loc["lentilha", "proteina_100g"]
    assert proteina_lentilha == pytest.approx(proteina_carne, rel=1e-3)


def test_mais_barato_usa_preco_por_kg(saidas):
    # no Atacadão, o macarrão de R$ 2,15 (500 g) tem que ganhar: R$ 4,30 o quilo, ou R$ 4,73 na segunda semana
    itens = saidas["itens"].query("mercado == 'atacadao_cuiaba'").set_index("item")
    assert itens.loc["macarrao", "preco_unit"] == pytest.approx(4.73)


def test_produto_esgotado_nao_entra(saidas):
    # o feijão do Comper estava esgotado na primeira coleta
    itens = saidas["itens"].query("mercado == 'comper_cuiaba'").set_index("item")
    assert pd.isna(itens.loc["feijao", "preco_unit"])


def test_par_incompleto_fica_fora_das_duas_cestas(saidas):
    # ovos x proteína de soja: a soja não estava à venda, então o par não entra em nenhuma cesta
    cestas = saidas["cestas"]
    assert not cestas["pares_lista"].str.contains("proteina_3").any()


@pytest.mark.parametrize("data", [PRIMEIRA, SEGUNDA])
def test_cesta_soma_base_e_pares(saidas, data):
    da_semana = "escopo == 'cuiaba' and data == @data"
    escopo = saidas["precos_por_escopo"].query(da_semana).set_index("item")["preco_unit"]
    con = pl.conectar(":memory:")
    pl.carregar(con)
    q = pd.read_sql("SELECT * FROM v_quantidades", con).set_index("item")
    linha = saidas["cestas"].query(da_semana).iloc[0]
    pares = linha.pares_lista.split(", ")
    usados = q[(q.cesta == "base") | q.par.isin(pares)]
    comum = sum(usados.loc[i, "qtd_mes"] * escopo[i] for i in usados[usados.cesta != "vegana"].index if i in escopo)
    assert linha.cesta_comum == pytest.approx(comum, abs=0.01)


def test_consultas_tem_nome_e_terminam_em_select():
    blocos = pl.consultas((pl.SQL / "analises.sql").read_text(encoding="utf-8"))
    assert {"cestas", "pares", "evolucao", "disponibilidade"} <= set(blocos)
    assert all(b[-1].upper().startswith(("SELECT", "WITH")) for b in blocos.values())


@pytest.mark.parametrize("data", [PRIMEIRA, SEGUNDA])
def test_trocas_explicam_a_diferenca_entre_as_cestas(saidas, data):
    # a base é igual nas duas cestas, então a diferença tem que ser a soma do que cada troca muda
    da_semana = "escopo == 'cuiaba' and data == @data"
    pares = saidas["pares"].query(da_semana)
    linha = saidas["cestas"].query(da_semana).iloc[0]
    usados = pares[pares.par.isin(linha.pares_lista.split(", "))]
    diferenca = (usados.vegano_mes - usados.comum_mes).sum()
    assert linha.cesta_vegana - linha.cesta_comum == pytest.approx(diferenca, abs=0.05)


def test_melhor_preco_da_cidade_so_usa_lojas_da_cidade(saidas):
    escopo = saidas["precos_por_escopo"]
    cidade = escopo.query("tipo == 'cidade'")
    lojas = pl.ler_mercados().set_index("mercado")["cidade"]
    assert (cidade["onde"].map(lojas) == cidade["cidade"]).all()


def test_cada_cidade_tem_sua_serie(saidas):
    evolucao = saidas["evolucao"]
    assert not evolucao.duplicated(["cidade", "data"]).any()
    assert set(evolucao["cidade"]) <= set(pl.ler_mercados()["cidade"])
