# Validando mudanças no `luqum` com Apache Solr 9 (oráculo)

English version: [solr_oracle.md](solr_oracle.md)

Este guia mostra como subir uma instância local efêmera do **Apache Solr 9** (e opcionalmente do **Elasticsearch 8.x**) para validar a semântica de parsing e matching do `luqum` usando apenas dados sintéticos e sanitizados.

## 1. Subir o Solr 9 (obrigatório para o oráculo)

```bash
docker run -d --name solr-oracle-test --rm -p 18983:8983 \
  solr:9-slim solr-precreate oracle
```

Aguardar ficar pronto:

```bash
curl -sS "http://localhost:18983/solr/oracle/admin/ping" | head -n 5
```

## 2. Subir o Elasticsearch 8.10.0 (opcional, para paridade 1:1)

```bash
docker run -d --name es-oracle-test --rm -p 19200:9200 \
  -e "discovery.type=single-node" \
  -e "xpack.security.enabled=false" \
  -e "ES_JAVA_OPTS=-Xms512m -Xmx512m" \
  docker.elastic.co/elasticsearch/elasticsearch:8.10.0
```

## 3. Executar a suíte de oráculo

```bash
# Somente regressões offline (pula os testes ao vivo)
PYTHONPATH=. pytest -v -o addopts="" tests/test_solr_oracle.py

# Com Apache Solr 9 real
SOLR_TEST_URL=http://localhost:18983/solr/oracle \
  PYTHONPATH=. pytest -v -o addopts="" tests/test_solr_oracle.py

# Com paridade Solr 9 x Elasticsearch 8.10.0
SOLR_TEST_URL=http://localhost:18983/solr/oracle \
ES_TEST_URL=http://localhost:19200 \
  PYTHONPATH=. pytest -v -o addopts="" tests/test_solr_oracle.py
```

## 4. Inspecionar `parsedquery` direto no Solr 9

Use `debugQuery=true` para comparar como o motor do Solr interpreta a expressão crua versus a saída do `luqum`:

```bash
curl -sG "http://localhost:18983/solr/oracle/select" \
  --data-urlencode 'q=("foo" "bar") NOT ("baz" "qux")' \
  --data-urlencode 'q.op=OR' \
  --data-urlencode 'df=text_g' \
  --data-urlencode 'debugQuery=true' \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print("docs:", [x["id"] for x in d["response"]["docs"]]); print("parsed:", d["debug"]["parsedquery"])'
```

## 5. Encerrar os containers efêmeros

```bash
docker stop solr-oracle-test es-oracle-test
```

## Regras para novos casos de teste

- Nunca commitar termos, URLs, nomes ou textos reais de clientes em `tests/test_solr_oracle.py` — use apenas placeholders (`foo`, `bar`, `baz`, `qux`, `alpha`, `beta`, etc.).
- Para cada novo caso de borda de sintaxe Solr, valide simultaneamente:
  1. a saída string de `UnknownOperationResolver(resolve_to=OrOperation, negation_as_and=True)`;
  2. o `parsedquery` do Solr 9 (`debugQuery=true`);
  3. a paridade do conjunto de IDs retornados entre Solr 9 e Elasticsearch 8.x.
