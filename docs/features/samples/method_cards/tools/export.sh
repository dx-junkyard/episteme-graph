#!/bin/sh
# 開発用 DB（読み取りだけ）から、カードの組み立てに使う材料を書き出す。作業フォルダで実行する。
# 前提: docker の開発用 Postgres コンテナ（episteme-graph-postgres-1）が動いていること。
set -e
PSQL="docker exec episteme-graph-postgres-1 psql -U episteme -d episteme -At -c"
$PSQL "select json_build_object('sid', s.id, 'doc', s.document_id, 'title', coalesce(d.title,d.filename), 'did', s.agent_derivation_id, 'idx', s.step_index,
 'chain', s.chain_type, 'op', s.operation, 'reason', s.agent_payload->>'reason', 'assumptions', s.agent_payload->'assumption_refs',
 'in', s.input_equation_ids, 'out', s.output_equation_ids, 'ev', s.source_evidence_ids)
from knowledge_derivation_steps s join documents d on d.id=s.document_id
where s.superseded_at is null and s.chain_type in ('equation_chain','mixed_chain','system_level')
order by s.document_id, s.agent_derivation_id, s.step_index" > steps.jsonl
$PSQL "select json_build_object('doc', document_id, 'eid', agent_equation_id, 'label', label, 'latex', latex, 'summary', left(agent_payload->'semantics'->>'summary',300))
from knowledge_equations where superseded_at is null" > eqs.jsonl
$PSQL "select json_build_object('doc', document_id, 'eid', agent_evidence_id, 'text', evidence_text) from knowledge_evidence where superseded_at is null" > evid.jsonl
wc -l steps.jsonl eqs.jsonl evid.jsonl
# このあと: 同じ要約の手順をまとめて uniq_full.json / papers.json / items_index.jsonl を作る（設計書 §19.1）。
