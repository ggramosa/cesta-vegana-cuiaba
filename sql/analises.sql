-- Consultas que alimentam o painel. Cada uma começa com "-- nome:" e vira um arquivo em data/processed.
--
-- "escopo" é onde a cesta é comprada: numa loja só (tipo = 'loja') ou pegando o mais barato
-- entre as lojas da cidade (tipo = 'cidade', e o escopo é o nome da cidade).

-- nome: precos_por_escopo
-- junta o mais barato de cada loja com o melhor preço de cada cidade, para as outras consultas usarem
DROP VIEW IF EXISTS v_escopo;
CREATE VIEW v_escopo AS
SELECT data, mercado AS escopo, 'loja' AS tipo, cidade, item, produto, preco_unit, mercado AS onde FROM v_mais_barato
UNION ALL
SELECT data, cidade AS escopo, 'cidade' AS tipo, cidade, item, produto, preco_unit, onde FROM v_mais_barato_cidade;
SELECT * FROM v_escopo ORDER BY data, cidade, escopo, item;

-- nome: pares
-- cada item da cesta comum contra o seu substituto vegano: preço por kg (ou litro), por 100 g de proteína
-- e quanto cada lado pesa na cesta do mês
WITH comum AS (
    SELECT * FROM itens WHERE cesta = 'comum'
), vegana AS (
    SELECT * FROM itens WHERE cesta = 'vegana'
)
SELECT e1.data,
       e1.escopo,
       e1.tipo,
       e1.cidade,
       c.par,
       c.nome                    AS comum,
       v.nome                    AS vegano,
       c.unidade,
       e1.preco_unit             AS comum_preco_unit,
       e2.preco_unit             AS vegano_preco_unit,
       ROUND(100.0 * (e2.preco_unit - e1.preco_unit) / e1.preco_unit, 1) AS diferenca_pct,
       ROUND(e1.preco_unit * 10 / c.proteina_100g, 2) AS comum_preco_100g_proteina,
       ROUND(e2.preco_unit * 10 / v.proteina_100g, 2) AS vegano_preco_100g_proteina,
       q1.qtd_mes                AS comum_qtd_mes,
       q2.qtd_mes                AS vegano_qtd_mes,
       ROUND(q1.qtd_mes * e1.preco_unit, 2) AS comum_mes,
       ROUND(q2.qtd_mes * e2.preco_unit, 2) AS vegano_mes
FROM comum c
JOIN vegana v ON v.par = c.par
JOIN v_quantidades q1 ON q1.item = c.item
JOIN v_quantidades q2 ON q2.item = v.item
JOIN v_escopo e1 ON e1.item = c.item
JOIN v_escopo e2 ON e2.item = v.item AND e2.data = e1.data AND e2.escopo = e1.escopo
ORDER BY e1.data, e1.cidade, e1.escopo, c.par;

-- nome: cestas
-- total da cesta do mês. Um par só entra quando os dois lados têm preço naquela coleta,
-- para as duas cestas serem comparadas com as mesmas trocas.
DROP VIEW IF EXISTS v_cestas;
CREATE VIEW v_cestas AS
WITH pares_completos AS (
    SELECT e.data, e.escopo, q.par
    FROM v_escopo e
    JOIN v_quantidades q ON q.item = e.item
    WHERE q.par IS NOT NULL
    GROUP BY e.data, e.escopo, q.par
    HAVING COUNT(DISTINCT q.cesta) = 2
), linhas AS (
    SELECT e.data, e.escopo, e.tipo, e.cidade, q.cesta, q.item, q.qtd_mes * e.preco_unit AS valor
    FROM v_escopo e
    JOIN v_quantidades q ON q.item = e.item
    LEFT JOIN pares_completos pc ON pc.data = e.data AND pc.escopo = e.escopo AND pc.par = q.par
    WHERE q.cesta = 'base' OR pc.par IS NOT NULL
), totais AS (
    SELECT data, escopo, tipo, cidade,
           SUM(CASE WHEN cesta = 'base' THEN valor ELSE 0 END)   AS base,
           SUM(CASE WHEN cesta = 'comum' THEN valor ELSE 0 END)  AS so_comum,
           SUM(CASE WHEN cesta = 'vegana' THEN valor ELSE 0 END) AS so_vegana,
           COUNT(CASE WHEN cesta = 'base' THEN 1 END)            AS itens_base
    FROM linhas
    GROUP BY data, escopo, tipo, cidade
)
SELECT t.data, t.escopo, t.tipo, t.cidade,
       ROUND(t.base + t.so_comum, 2)  AS cesta_comum,
       ROUND(t.base + t.so_vegana, 2) AS cesta_vegana,
       ROUND(100.0 * (t.so_vegana - t.so_comum) / (t.base + t.so_comum), 1) AS diferenca_pct,
       t.itens_base,
       (SELECT COUNT(*) FROM pares_completos pc WHERE pc.data = t.data AND pc.escopo = t.escopo) AS pares,
       (SELECT GROUP_CONCAT(par, ', ') FROM pares_completos pc WHERE pc.data = t.data AND pc.escopo = t.escopo) AS pares_lista
FROM totais t;
SELECT * FROM v_cestas ORDER BY data, cidade, tipo, escopo;

-- nome: evolucao
-- a cesta de cada cidade semana a semana, com a variação em relação à coleta anterior (LAG)
SELECT data, cidade, cesta_comum, cesta_vegana, diferenca_pct, pares,
       ROUND(100.0 * (cesta_comum / LAG(cesta_comum) OVER (PARTITION BY cidade ORDER BY data) - 1), 1)   AS var_comum_pct,
       ROUND(100.0 * (cesta_vegana / LAG(cesta_vegana) OVER (PARTITION BY cidade ORDER BY data) - 1), 1) AS var_vegana_pct
FROM v_cestas
WHERE tipo = 'cidade'
ORDER BY cidade, data;

-- nome: disponibilidade
-- quantos produtos de cada cesta estavam à venda em cada loja
SELECT p.data, m.cidade, p.mercado, i.cesta,
       SUM(p.disponivel) AS a_venda,
       COUNT(*)          AS acompanhados,
       ROUND(100.0 * SUM(p.disponivel) / COUNT(*), 0) AS a_venda_pct
FROM precos p
JOIN itens i ON i.item = p.item
JOIN mercados m ON m.mercado = p.mercado
GROUP BY p.data, m.cidade, p.mercado, i.cesta
ORDER BY p.data, m.cidade, p.mercado, i.cesta;

-- nome: itens
-- preço por kg ou litro de cada item, em cada loja, na coleta mais recente daquela loja
WITH ultima AS (
    SELECT mercado, MAX(data) AS data FROM precos GROUP BY mercado
)
SELECT i.item, i.nome, i.cesta, i.par, i.unidade,
       m.cidade, m.mercado, u.data,
       b.preco_unit, b.produto
FROM itens i
CROSS JOIN mercados m
JOIN ultima u ON u.mercado = m.mercado
LEFT JOIN v_mais_barato b ON b.item = i.item AND b.mercado = m.mercado AND b.data = u.data
ORDER BY m.cidade, m.mercado, CASE i.cesta WHEN 'base' THEN 0 WHEN 'comum' THEN 1 ELSE 2 END, i.par, i.item;

-- nome: veganos_industrializados
-- em quantas coletas cada vegano industrializado apareceu à venda em alguma loja de cada cidade
WITH por_coleta AS (
    SELECT v.data, m.cidade, v.produto_buscado,
           MAX(v.encontrados) AS encontrados,
           MAX(NULLIF(v.exemplo, '')) AS exemplo
    FROM veganos_industrializados v
    JOIN mercados m ON m.mercado = v.mercado
    GROUP BY v.data, m.cidade, v.produto_buscado
)
SELECT cidade, produto_buscado,
       SUM(CASE WHEN encontrados > 0 THEN 1 ELSE 0 END) AS coletas_com,
       COUNT(*) AS coletas,
       MAX(exemplo) AS exemplo
FROM por_coleta
GROUP BY cidade, produto_buscado
ORDER BY cidade, produto_buscado;
