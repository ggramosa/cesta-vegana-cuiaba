-- Tabelas do banco. O pipeline apaga e recria tudo a cada execução, a partir dos CSV de data/raw e config.

DROP TABLE IF EXISTS mercados;
DROP TABLE IF EXISTS itens;
DROP TABLE IF EXISTS produtos;
DROP TABLE IF EXISTS precos;
DROP TABLE IF EXISTS veganos_industrializados;

-- o que entra em cada cesta
CREATE TABLE itens (
    item          TEXT PRIMARY KEY,
    nome          TEXT NOT NULL,
    cesta         TEXT NOT NULL CHECK (cesta IN ('base', 'comum', 'vegana')),
    par           TEXT,            -- liga o item da cesta comum ao seu substituto vegano
    unidade       TEXT NOT NULL CHECK (unidade IN ('kg', 'L')),
    qtd_mes       REAL,            -- quanto uma pessoa compra por mês
    proteina_100g REAL             -- gramas de proteína em 100 g do alimento cru (Tabela TACO)
);

-- lojas de onde coleto, e a cidade de cada uma
CREATE TABLE mercados (
    mercado TEXT PRIMARY KEY,
    rede    TEXT NOT NULL CHECK (rede IN ('comper', 'atacadao')),
    cidade  TEXT NOT NULL,
    loja    TEXT NOT NULL,
    codigo  TEXT NOT NULL,   -- id da loja no site (Comper) ou do vendedor (Atacadão)
    cep     TEXT NOT NULL
);

-- produtos que acompanho em cada rede. O mesmo código vale para todas as lojas da rede.
CREATE TABLE produtos (
    item       TEXT NOT NULL REFERENCES itens (item),
    rede       TEXT NOT NULL CHECK (rede IN ('comper', 'atacadao')),
    produto_id TEXT NOT NULL,
    caminho    TEXT,
    quantidade REAL NOT NULL CHECK (quantidade > 0),  -- kg ou litros na embalagem
    PRIMARY KEY (rede, produto_id)
);

-- uma linha por produto por coleta
CREATE TABLE precos (
    data       TEXT NOT NULL,
    mercado    TEXT NOT NULL REFERENCES mercados (mercado),
    loja       TEXT NOT NULL,
    item       TEXT NOT NULL REFERENCES itens (item),
    produto_id TEXT NOT NULL,
    produto    TEXT,
    preco      REAL,
    disponivel INTEGER NOT NULL CHECK (disponivel IN (0, 1)),
    quantidade REAL NOT NULL,
    PRIMARY KEY (data, mercado, produto_id)
);

CREATE TABLE veganos_industrializados (
    data            TEXT NOT NULL,
    mercado         TEXT NOT NULL REFERENCES mercados (mercado),
    produto_buscado TEXT NOT NULL,
    encontrados     INTEGER NOT NULL,
    exemplo         TEXT,
    PRIMARY KEY (data, mercado, produto_buscado)
);

-- preço por kg ou litro de tudo que estava à venda
CREATE VIEW v_preco_unitario AS
SELECT p.data, p.mercado, m.cidade, p.item, p.produto_id, p.produto,
       p.preco, p.quantidade,
       ROUND(p.preco / p.quantidade, 2) AS preco_unit
FROM precos p
JOIN mercados m ON m.mercado = p.mercado
WHERE p.disponivel = 1 AND p.preco > 0;

-- o produto mais barato de cada item, em cada mercado e em cada coleta
CREATE VIEW v_mais_barato AS
SELECT data, mercado, cidade, item, produto, preco_unit
FROM (
    SELECT v.*,
           ROW_NUMBER() OVER (PARTITION BY data, mercado, item ORDER BY preco_unit, produto_id) AS ordem
    FROM v_preco_unitario v
)
WHERE ordem = 1;

-- o mais barato de cada item entre as lojas da mesma cidade ("melhor preço da cidade")
CREATE VIEW v_mais_barato_cidade AS
SELECT data, cidade, item, produto, preco_unit, mercado AS onde
FROM (
    SELECT b.*,
           ROW_NUMBER() OVER (PARTITION BY data, cidade, item ORDER BY preco_unit, mercado) AS ordem
    FROM v_mais_barato b
)
WHERE ordem = 1;

-- quantidade de cada item na cesta do mês.
-- nos pares de proteína, o vegano entra na quantidade que dá a mesma proteína do item que ele substitui
CREATE VIEW v_quantidades AS
SELECT i.item, i.cesta, i.par,
       CASE
           WHEN i.cesta = 'vegana' AND i.proteina_100g IS NOT NULL
               THEN ROUND(c.qtd_mes * c.proteina_100g / i.proteina_100g, 3)
           ELSE i.qtd_mes
       END AS qtd_mes
FROM itens i
LEFT JOIN itens c ON c.par = i.par AND c.cesta = 'comum' AND i.cesta = 'vegana';
