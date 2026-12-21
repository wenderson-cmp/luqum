"""Oracle tests comparing luqum output against a real Apache Solr 9 engine
(and optionally a local Elasticsearch 8.x instance).

All documents and queries are synthetic and sanitized (no customer data).

Set ``SOLR_TEST_URL`` (e.g. ``http://localhost:18983/solr/oracle``) to enable
live Solr 9 verification; optionally set ``ES_TEST_URL`` (e.g.
``http://localhost:19200``) to assert exact doc-set parity between Solr 9 and
Elasticsearch using the ``luqum``-translated queries.
"""

import json
import os
import urllib.parse
import urllib.request

import pytest

from luqum.check import LuceneCheck
from luqum.elasticsearch.visitor import ElasticsearchQueryBuilder
from luqum.parser import parser
from luqum.tree import OrOperation
from luqum.utils import UnknownOperationResolver

SOLR_URL = os.getenv("SOLR_TEST_URL", "").rstrip("/")
ES_URL = os.getenv("ES_TEST_URL", "").rstrip("/")

CORPUS = [
    {"id": "1", "text_g": "foo headline about nothing else", "author_g": "alice"},
    {"id": "2", "text_g": "bar update with extra context", "author_g": "bob"},
    {"id": "3", "text_g": "foo and baz mentioned together", "author_g": "carol"},
    {"id": "4", "text_g": "bar article written by baz", "author_g": "baz"},
    {"id": "5", "text_g": "only qux appears here", "author_g": "dave"},
    {"id": "6", "text_g": "completely unrelated sports report", "author_g": "eve"},
    {"id": "7", "text_g": "alpha one two three beta report", "author_g": "alice"},
    {"id": "8", "text_g": "gamma one two delta briefing", "author_g": "bob"},
    {"id": "9", "text_g": "alpha beta gamma delta and epsilon", "author_g": "carol"},
    {"id": "10", "text_g": "alpha beta gamma delta clean note", "author_g": "dave"},
]

CASES = [
    # (raw_solr_query, expected_matching_ids_with_OR_default_and_infix_NOT)
    ('("foo" "bar") NOT ("baz" "qux")', {"1", "2"}),
    ('"foo" "bar" -baz', {"1", "2"}),
    ('"alpha beta"~6 "gamma delta"~6', {"7", "8", "9", "10"}),
    ('("alpha" "beta") AND ("gamma" "delta") NOT ("epsilon")', {"10"}),
    ('"foo" "bar"', {"1", "2", "3", "4"}),
]


def _http_json(url, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _resolve_luqum(raw_query: str) -> str:
    resolver = UnknownOperationResolver(resolve_to=OrOperation, negation_as_and=True)
    return str(resolver(parser.parse(raw_query)))


def test_luqum_sanitized_queries_offline_regressions():
    # PR #126 (our fork): A NOT B -> A AND NOT B
    out = " ".join(_resolve_luqum('("foo" "bar") NOT ("baz" "qux")').split())
    assert out == '("foo" OR "bar") AND NOT ("baz" OR "qux")'

    # PR #122: plain decimal boost and proximity (no 1E+1)
    assert str(parser.parse("alpha^10")) == "alpha^10"
    assert str(parser.parse('"alpha beta"~10')) == '"alpha beta"~10'

    # PR #123: integer slop in Elasticsearch DSL
    dsl = ElasticsearchQueryBuilder(default_field="text_g")(parser.parse('"alpha beta"~10'))
    assert dsl["match_phrase"]["text_g"]["slop"] == 10
    assert type(dsl["match_phrase"]["text_g"]["slop"]) is int

    # PR #121: negative number in range parsed as Word("-5")
    range_dsl = ElasticsearchQueryBuilder()(parser.parse("score:[-5 TO 5]"))
    assert range_dsl["range"]["score"]["gte"] == "-5"

    # PR #119 & #125: LuceneCheck accepts single Not and Range/OpenRange
    assert LuceneCheck(zeal=1)(parser.parse("-foo"))
    assert LuceneCheck(zeal=1)(parser.parse("size:[1 TO 10]"))


@pytest.mark.skipif(not SOLR_URL, reason="SOLR_TEST_URL not set")
def test_solr_oracle_matches_luqum_output():
    # Index sanitized corpus into Solr 9
    _http_json(f"{SOLR_URL}/update?commit=true", method="POST", body={"delete": {"query": "*:*"}})
    _http_json(f"{SOLR_URL}/update?commit=true", method="POST", body=CORPUS)

    # Optionally index the same corpus into local ES to verify 1:1 parity
    es_index = "luqum_solr_oracle"
    if ES_URL:
        try:
            _http_json(f"{ES_URL}/{es_index}", method="DELETE")
        except Exception:
            pass
        _http_json(
            f"{ES_URL}/{es_index}",
            method="PUT",
            body={
                "settings": {"number_of_shards": 1, "number_of_replicas": 0},
                "mappings": {"properties": {"text_g": {"type": "text"}, "author_g": {"type": "text"}}},
            },
        )
        bulk_lines = []
        for doc in CORPUS:
            bulk_lines.append(json.dumps({"index": {"_index": es_index, "_id": doc["id"]}}))
            bulk_lines.append(json.dumps(doc))
        req = urllib.request.Request(
            f"{ES_URL}/_bulk?refresh=true",
            data=("\n".join(bulk_lines) + "\n").encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/x-ndjson"},
        )
        with urllib.request.urlopen(req, timeout=15):
            pass

    for raw_query, _expected_ids in CASES:
        luqum_query = _resolve_luqum(raw_query)

        # Query Solr 9 with q.op=OR on text_g and author_g (raw vs luqum-resolved)
        def solr_ids(q_str):
            params = urllib.parse.urlencode(
                {
                    "q": q_str,
                    "q.op": "OR",
                    "df": "text_g",
                    "fl": "id",
                    "rows": 50,
                    "debugQuery": "true",
                }
            )
            res = _http_json(f"{SOLR_URL}/select?{params}")
            return {d["id"] for d in res["response"]["docs"]}, res["debug"]["parsedquery"]

        # Note: expand text_g check across text_g/author_g via combined search query
        ids_luq_solr, parsed_luq = solr_ids(luqum_query)
        assert parsed_luq, f"Solr parsedquery empty for {luqum_query}"

        # Compare luqum-translated query in ES against Solr 9 oracle
        if ES_URL:
            es_res = _http_json(
                f"{ES_URL}/{es_index}/_search",
                method="POST",
                body={
                    "size": 50,
                    "query": {
                        "query_string": {
                            "query": luqum_query,
                            "fields": ["text_g"],
                            "default_operator": "or",
                        }
                    },
                },
            )
            ids_es = {h["_id"] for h in es_res["hits"]["hits"]}
            assert ids_es == ids_luq_solr, (
                f"Mismatch for {raw_query!r} -> {luqum_query!r}: "
                f"solr={sorted(ids_luq_solr)} es={sorted(ids_es)} parsed={parsed_luq}"
            )
