# Validating `luqum` Changes with Apache Solr 9 (Oracle)

Versão em português: [solr_oracle.pt-BR.md](solr_oracle.pt-BR.md)

This guide explains how to spin up an ephemeral local **Apache Solr 9** instance (and optionally **Elasticsearch 8.x**) to validate `luqum` parsing and matching semantics using synthetic, sanitized data only.

## 1. Start Solr 9 (required for the oracle)

```bash
docker run -d --name solr-oracle-test --rm -p 18983:8983 \
  solr:9-slim solr-precreate oracle
```

Wait until it responds:

```bash
curl -sS "http://localhost:18983/solr/oracle/admin/ping" | head -n 5
```

## 2. Start Elasticsearch 8.10.0 (optional, for 1:1 parity)

```bash
docker run -d --name es-oracle-test --rm -p 19200:9200 \
  -e "discovery.type=single-node" \
  -e "xpack.security.enabled=false" \
  -e "ES_JAVA_OPTS=-Xms512m -Xmx512m" \
  docker.elastic.co/elasticsearch/elasticsearch:8.10.0
```

## 3. Run the Oracle Test Suite

```bash
# Offline regression checks only (live oracle test is skipped)
PYTHONPATH=. pytest -v -o addopts="" tests/test_solr_oracle.py

# Against a real Apache Solr 9 instance
SOLR_TEST_URL=http://localhost:18983/solr/oracle \
  PYTHONPATH=. pytest -v -o addopts="" tests/test_solr_oracle.py

# Full Solr 9 x Elasticsearch 8.10.0 parity check
SOLR_TEST_URL=http://localhost:18983/solr/oracle \
ES_TEST_URL=http://localhost:19200 \
  PYTHONPATH=. pytest -v -o addopts="" tests/test_solr_oracle.py
```

## 4. Inspect `parsedquery` Directly in Solr 9

Use `debugQuery=true` to compare how Solr parses the raw expression versus the `luqum`-resolved query:

```bash
curl -sG "http://localhost:18983/solr/oracle/select" \
  --data-urlencode 'q=("foo" "bar") NOT ("baz" "qux")' \
  --data-urlencode 'q.op=OR' \
  --data-urlencode 'df=text_g' \
  --data-urlencode 'debugQuery=true' \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print("docs:", [x["id"] for x in d["response"]["docs"]]); print("parsed:", d["debug"]["parsedquery"])'
```

## 5. Stop the Ephemeral Containers

```bash
docker stop solr-oracle-test es-oracle-test
```

## Guidelines for New Test Cases

- Never commit real customer terms, URLs, names, or texts into `tests/test_solr_oracle.py` — use placeholders only (`foo`, `bar`, `baz`, `qux`, `alpha`, `beta`, etc.).
- For each new Solr syntax edge case, verify:
  1. the string output of `UnknownOperationResolver(resolve_to=OrOperation, negation_as_and=True)`;
  2. Solr 9's `parsedquery` (`debugQuery=true`);
  3. exact document ID parity between Solr 9 and Elasticsearch 8.x.
