# Ser vegano é mais caro? Cesta vegana × cesta comum em Cuiabá

Todo mundo me pergunta se ser vegana não sai caro. Em vez de responder no achismo, montei um coletor que toda segunda-feira pega os preços de duas lojas online de Cuiabá, guarda num banco SQLite e atualiza um painel comparando a cesta do mês de quem é vegano com a de quem não é.

[Ver o painel](https://ggramosa.github.io/cesta-vegana-cuiaba/)

Usei Python (requests e pandas) para a coleta e a limpeza, SQL para as análises e HTML/JavaScript puro para os gráficos. O GitHub Actions roda tudo sozinho toda semana.

## O que eu descobri na primeira coleta (18/12/2026)

Com o melhor preço de Cuiabá, a cesta vegana saiu 14% mais cara: R$ 257,70 contra R$ 226,02. Mas quase toda a diferença vem de um item só, o leite. A bebida vegetal mais barata custava R$ 16,67 o litro, quase o triplo do leite de caixinha.

Na proteína, depende da troca. A lentilha sai bem mais barata que a carne moída: R$ 10,75 contra R$ 20,49 por 100 g de proteína. Já o grão-de-bico perde para o frango congelado do atacado (R$ 8,83 contra R$ 7,40).

O que mais me surpreendeu foi o que não existe. Nenhuma das duas lojas vendia online queijo, iogurte, requeijão, hambúrguer ou salsicha veganos, e nem tofu ou proteína de soja. Por isso a cesta vegana daqui é de comida comum, e o painel acompanha semana a semana se esses produtos aparecem.

## Como funciona

- `config/itens.csv`: os itens das duas cestas, a quantidade do mês e a proteína de cada um
- `config/produtos.csv`: os produtos que acompanho em cada mercado (2 a 5 por item, porque sempre tem algum em falta)
- `coletor/coletar.py`: entra na página de cada produto e guarda preço e estoque em `data/raw/precos.csv`
- `etl/pipeline.py`: confere os dados (preço por kg absurdo, produto repetido, par sem vegano) e carrega tudo no SQLite
- `sql/schema.sql`: as tabelas e as views de preço por kg e do produto mais barato (`ROW_NUMBER`)
- `sql/analises.sql`: as análises. Usei CTEs, funções de janela (`ROW_NUMBER`, `LAG`) e `HAVING` para só comparar trocas que têm preço dos dois lados
- `dashboard/`: o painel, publicado no GitHub Pages
- `tests/`: testes com pytest, do coletor e das contas

Para rodar:

```bash
pip install -r requirements.txt
python coletor/coletar.py   # coleta de hoje (uma vez por dia)
python etl/pipeline.py      # monta o banco e o painel
pytest
```

## As regras da comparação

- A cesta é a compra de um mês para uma pessoa. As duas têm a mesma base: arroz, feijão, macarrão de sêmola (sem ovo), óleo, açúcar, café, banana e tomate.
- As trocas são carne moída por lentilha, frango por grão-de-bico, ovos por proteína de soja, leite por bebida vegetal e maionese por maionese vegana.
- Nas trocas de proteína, o vegano entra na quantidade que dá a mesma proteína, com os valores da Tabela TACO (Unicamp). 1,5 kg de carne moída vira 1,29 kg de lentilha.
- Uma troca só entra quando os dois lados estão à venda naquela semana. Assim as duas cestas são comparadas sempre com as mesmas trocas.
- De cada item, uso o produto mais barato por kg ou litro entre os que acompanho.

## Os mercados e a coleta

- **Comper, loja Jardim Itália**, que entrega em Cuiabá e Várzea Grande. O robots.txt do site libera as páginas de produto e bloqueia a busca, então guardo o link fixo de cada produto e leio o preço dos dados estruturados da página (JSON-LD). Para achar os produtos sem usar a busca, usei o sitemap.
- **Atacadão, loja Tijucal**. Os preços vêm da mesma consulta que o carrinho do site faz, para a loja de Cuiabá. Escolhi a Tijucal porque é a que tinha frango, ovos e frios à venda online.

O coletor confere o robots.txt antes de cada página, espera 3 segundos entre uma e outra e se identifica como projeto de estudo. São uns 80 acessos por semana, somando os dois sites.

## Limitações

- São preços da loja online, que podem ser diferentes dos da loja física.
- O Atacadão vende alguns itens em caixa (banana de 18 kg, tomate de 17 kg). Converto para o preço por kg, mas ninguém compra 18 kg de banana para um mês.
- Se um mercado muda o link ou tira um produto, ele aparece como indisponível até eu atualizar o `produtos.csv`.

## O que eu ainda quero fazer

Incluir mais um mercado de Cuiabá quando algum abrir loja online, corrigir os valores pela inflação (IPCA) e comparar com a cesta básica do DIEESE.
