import json, re
from sqlalchemy import text
from core.postgres import get_session
EXCL={"3a717453-e6c2-493c-b4a2-e0cc9cf4349e","3ae398d3-60d4-41eb-bb9d-e91d74acfba8"}
P=("problem_statement","method_motivation","limitation","uncertainty"); L=("approximation","assumption"); M=("method_choice",)
s=get_session(); out=[]
try:
    docs=s.execute(text("select d.id::text, coalesce(nullif(d.title,''), d.filename), d.filename from documents d where exists (select 1 from theory_claims_live c where c.document_id=d.id) order by 2")).fetchall()
    for did,title,fn in docs:
        if did in EXCL: continue
        rows=s.execute(text("""select c.claim_type, c.text, c.stable_key, coalesce(ch.chunk_index, 999999) ci, c.origin, c.parent_claim_id is not null child
          from theory_claims_live c left join chunks ch on ch.id=c.chunk_id
          where c.document_id=cast(:d as uuid) and c.claim_type = any(:t) order by ci, c.created_at"""),{"d":did,"t":list(P+L+M)}).fetchall()
        art=s.execute(text("""select a.stage, a.payload from document_analysis_artifacts a join document_analysis_runs r on r.id=a.run_id
          where r.document_id=cast(:d as uuid) and a.stage in ('paper_skeleton','thesis_reconstruction') order by r.created_at desc"""),{"d":did}).fetchall()
        ctx={}
        for st,pl in art:
            pl=pl if isinstance(pl,dict) else json.loads(pl)
            if st=="paper_skeleton" and "goal" not in ctx:
                ctx["goal"]=str(pl.get("paper_goal") or (pl.get("skeleton") or {}).get("paper_goal") or "")[:600]
            if st=="thesis_reconstruction" and "question" not in ctx:
                ctx["question"]=str(pl.get("central_question") or "")[:600]
                ct=pl.get("central_thesis") or {}
                ctx["thesis"]=str(ct.get("text") if isinstance(ct,dict) else ct or "")[:800]
        seen=set(); items=[]; n={"P":0,"L":0,"M":0}
        for ct,tx,sk,ci,origin,child in rows:
            t=re.sub(r"\s+"," ",tx or "").strip()
            if len(t)<25 or t.lower() in seen: continue
            seen.add(t.lower())
            g="P" if ct in P else ("L" if ct in L else "M")
            n[g]+=1
            items.append({"h":"%s%d"%(g,n[g]),"type":ct,"pos":ci,"text":t[:420],"key":sk})
        out.append({"document_id":did,"title":title,"file":fn,"context":ctx,"items":items})
finally:
    s.close()
print("@@@"+json.dumps(out,ensure_ascii=False))
