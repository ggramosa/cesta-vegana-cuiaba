# Lê os CSV de config/ e data/raw/, confere, carrega no SQLite, roda as análises de sql/analises.sql
# e salva o resultado em data/processed/ e em dashboard/dados.js (que o painel lê).
# Rodar com: python etl/pipeline.py
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
CONFIG = RAIZ / "config"
RAW = RAIZ / "data" / "raw"
PROCESSED = RAIZ / "data" / "processed"
DB = RAIZ / "data" / "cesta.db"
SQL = RAIZ / "sql"
DADOS_JS = RAIZ / "dashboard" / "dados.js"


# ---------- leitura e validação ----------

def ler_itens(caminho: Path = CONFIG / "itens.csv") -> pd.DataFrame:
    df = pd.read_csv(caminho)
    assert df["item"].is_unique, "item repetido em itens.csv"
    assert set(df["cesta"]) <= {"base", "comum", "vegana"}, "cesta desconhecida"
    pares = df.dropna(subset=["par"]).groupby("par")["cesta"].apply(sorted)
    assert all(c == ["comum", "vegana"] for c in pares), "cada par precisa de um item comum e um vegano"
    com_proteina = df.dropna(subset=["proteina_100g"])
    assert com_proteina["proteina_100g"].between(1, 100).all(), "proteína fora de 1 a 100 g"
    # um par de proteína precisa da proteína dos dois lados, senão não dá para igualar as quantidades
    for par, grupo in df.dropna(subset=["par"]).groupby("par"):
        assert grupo["proteina_100g"].notna().all() or grupo["proteina_100g"].isna().all(), f"par {par} incompleto"
    sem_qtd = df[df["qtd_mes"].isna()]
    assert (sem_qtd["proteina_100g"].notna() & (sem_qtd["cesta"] == "vegana")).all(), \
        "só o vegano de um par de proteína pode ficar sem quantidade (ela é calculada)"
    return df


def ler_mercados(caminho: Path = CONFIG / "mercados.csv") -> pd.DataFrame:
    df = pd.read_csv(caminho, dtype=str)
    assert df["mercado"].is_unique, "loja repetida em mercados.csv"
    assert set(df["rede"]) <= {"comper", "atacadao"}, "rede desconhecida"
    # o escopo de uma cidade usa o nome dela; não pode ser igual ao de uma loja
    assert not set(df["cidade"]) & set(df["mercado"]), "cidade com o mesmo nome de uma loja"
    return df


def ler_produtos(itens: pd.DataFrame, caminho: Path = CONFIG / "produtos.csv") -> pd.DataFrame:
    df = pd.read_csv(caminho, dtype={"produto_id": str})
    assert not df.duplicated(["rede", "produto_id"]).any(), "produto repetido"
    assert df["item"].isin(itens["item"]).all(), "produto de um item que não existe"
    assert (df["quantidade"] > 0).all()
    return df


def ler_precos(itens: pd.DataFrame, mercados: pd.DataFrame, caminho: Path = RAW / "precos.csv") -> pd.DataFrame:
    df = pd.read_csv(caminho, dtype={"produto_id": str})
    assert df["mercado"].isin(mercados["mercado"]).all(), "preço de uma loja que não está em mercados.csv"
    df["data"] = pd.to_datetime(df["data"], format="%Y-%m-%d").dt.strftime("%Y-%m-%d")
    assert not df.duplicated(["data", "mercado", "produto_id"]).any(), "produto coletado duas vezes no mesmo dia"
    assert df["item"].isin(itens["item"]).all()
    a_venda = df[df["disponivel"] == 1]
    assert a_venda["preco"].notna().all() and (a_venda["preco"] > 0).all(), "produto à venda sem preço"
    # um preço por kg absurdo quase sempre é quantidade errada no produtos.csv
    preco_unit = a_venda["preco"] / a_venda["quantidade"]
    assert preco_unit.between(0.5, 500).all(), "preço por kg ou litro fora do esperado"
    return df


def ler_monitor(caminho: Path = RAW / "veganos_industrializados.csv") -> pd.DataFrame:
    df = pd.read_csv(caminho, keep_default_na=False)
    assert (df["encontrados"] >= 0).all()
    return df


# ---------- banco ----------

def conectar(caminho: Path | str = DB) -> sqlite3.Connection:
    return sqlite3.connect(caminho)


def carregar(con: sqlite3.Connection, raw: Path = RAW) -> None:
    con.executescript((SQL / "schema.sql").read_text(encoding="utf-8"))
    itens = ler_itens()
    mercados = ler_mercados()
    tabelas = {
        "mercados": mercados,
        "itens": itens,
        "produtos": ler_produtos(itens),
        "precos": ler_precos(itens, mercados, raw / "precos.csv"),
        "veganos_industrializados": ler_monitor(raw / "veganos_industrializados.csv"),
    }
    for nome, df in tabelas.items():
        df.to_sql(nome, con, if_exists="append", index=False)
    con.commit()


def consultas(texto: str) -> dict[str, list[str]]:
    """Separa o analises.sql em blocos '-- nome: x', cada um com seus comandos."""
    blocos = {}
    for nome, corpo in re.findall(r"-- nome: (\w+)\n(.*?)(?=\n-- nome: |\Z)", texto, flags=re.S):
        sem_comentario = "\n".join(l for l in corpo.splitlines() if not l.strip().startswith("--"))
        blocos[nome] = [c.strip() for c in sem_comentario.split(";") if c.strip()]
    return blocos


def exportar(con: sqlite3.Connection, destino: Path = PROCESSED) -> dict[str, pd.DataFrame]:
    destino.mkdir(parents=True, exist_ok=True)
    saidas = {}
    for nome, comandos in consultas((SQL / "analises.sql").read_text(encoding="utf-8")).items():
        for comando in comandos[:-1]:
            con.execute(comando)
        df = pd.read_sql(comandos[-1], con)
        df.to_csv(destino / f"{nome}.csv", index=False)
        saidas[nome] = df
    return saidas


def gravar_painel(saidas: dict[str, pd.DataFrame], destino: Path = DADOS_JS) -> None:
    datas = saidas["evolucao"]["data"]
    painel = {
        "atualizado_em": datas.max() if len(datas) else None,
        "coletas": int(datas.nunique()),
        "mercados": json.loads(ler_mercados()[["mercado", "rede", "cidade", "loja"]].to_json(orient="records", force_ascii=False)),
        **{nome: json.loads(df.to_json(orient="records", force_ascii=False))
           for nome, df in saidas.items() if nome != "precos_por_escopo"},
    }
    destino.write_text(
        "// gerado por etl/pipeline.py, não edite à mão\nwindow.PAINEL = "
        + json.dumps(painel, ensure_ascii=False, indent=1) + ";\n",
        encoding="utf-8",
    )


def main() -> None:
    if DB.exists():
        DB.unlink()
    con = conectar()
    carregar(con)
    saidas = exportar(con)
    gravar_painel(saidas)
    con.close()
    ultimas = saidas["evolucao"].groupby("cidade").tail(1)
    for _, l in ultimas.iterrows():
        print(f"{l.cidade} {l.data}: cesta comum R$ {l.cesta_comum:.2f}, vegana R$ {l.cesta_vegana:.2f} ({l.diferenca_pct:+.1f}%)")


if __name__ == "__main__":
    main()
