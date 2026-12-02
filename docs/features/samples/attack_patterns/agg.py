import json,glob,collections as C,sys
S=sys.argv[1]
mat={p["pid"]:p for p in json.load(open(S+"/all.json"))}
def load(pat):
    out={}
    for f in sorted(glob.glob(S+"/"+pat)):
        try: d=json.load(open(f))
        except Exception as e: print("BAD",f,e); continue
        for p in d["papers"]: out[p["pid"]]=p
    return out
r1=load("out_[0-9].json"); r2=load("out2_*.json")
print("r1 papers",len(r1),"r2 papers",len(r2),"missing r1",sorted(set(mat)-set(r1)))
OB=["small_ratio","unknown_part","coupled_degrees","observation_geometry","too_costly","finite_data","other"]
CO=["nothing","detail","determination","scope","other"]
def stats(rs,name):
    n=0;ob=C.Counter();co=C.Counter();st=C.Counter();cross=C.Counter();sure=0;badh=0;noh=0;sto=C.Counter();stc=C.Counter()
    for pid,p in rs.items():
        hs={x["h"] for x in mat[pid]["items"]}
        for r in p["readings"]:
            n+=1;o=r.get("obstacle_kind");c=r.get("concession_kind");k=r.get("strategy")
            ob[o if o in OB else "INVALID:"+str(o)]+=1;co[c if c in CO else "INVALID:"+str(c)]+=1;st[k]+=1;cross[(o,c)]+=1;sto[(k,o)]+=1;stc[(k,c)]+=1
            sure+=bool(r.get("sure"))
            allh=(r.get("obstacle_handles") or [])+(r.get("concession_handles") or [])+(r.get("method_handles") or [])
            badh+=sum(1 for h in allh if h not in hs)
            noh+= (not (r.get("obstacle_handles") or []))
    print("\n==",name,"readings",n,"sure",sure,"bad_handles",badh,"no_obstacle_handle",noh)
    print(" obstacle",[(k,ob[k]) for k in OB],{k:v for k,v in ob.items() if k not in OB})
    print(" concession",[(k,co[k]) for k in CO],{k:v for k,v in co.items() if k not in CO})
    print(" strategy",sorted(st.items(),key=lambda x:-x[1]))
    print(" cross obstacle x concession")
    print("   %-22s"%""+" ".join("%6s"%c[:6] for c in CO))
    for o in OB: print("   %-22s"%o+" ".join("%6d"%cross[(o,c)] for c in CO))
    return sto,stc,st
sto,stc,st=stats(r1,"r1")
stats(r2,"r2")
print("\n== strategy -> obstacle / concession (r1)")
for k,_ in sorted(st.items(),key=lambda x:-x[1]):
    print(" ",k,st[k],"| ob:",{o:v for (kk,o),v in sto.items() if kk==k},"| co:",{c:v for (kk,c),v in stc.items() if kk==k})
# agreement on 16 papers: per paper, compare multisets & match readings by shared obstacle handle
agree_o=agree_c=agree_k=pairs=0; jo=[];js=[]
for pid in r2:
    a=r1[pid]["readings"]; b=r2[pid]["readings"]
    A={r["strategy"] for r in a if r["strategy"]!="new"}; B={r["strategy"] for r in b if r["strategy"]!="new"}
    js.append(len(A&B)/max(1,len(A|B)))
    A={r["obstacle_kind"] for r in a}; B={r["obstacle_kind"] for r in b}; jo.append(len(A&B)/max(1,len(A|B)))
    for x in a:
        hx=set(x.get("obstacle_handles") or [])|set(x.get("concession_handles") or [])|set(x.get("method_handles") or [])
        best=None;bo=0
        for y in b:
            hy=set(y.get("obstacle_handles") or [])|set(y.get("concession_handles") or [])|set(y.get("method_handles") or [])
            ov=len(hx&hy)
            if ov>bo: bo=ov;best=y
        if best is not None:
            pairs+=1; agree_o+=x["obstacle_kind"]==best["obstacle_kind"]; agree_c+=x["concession_kind"]==best["concession_kind"]; agree_k+=x["strategy"]==best["strategy"]
print("\n== agreement (16 papers): matched pairs",pairs,"obstacle same",agree_o,"concession same",agree_c,"strategy same",agree_k)
print(" per-paper jaccard strategy set mean %.2f, obstacle set mean %.2f"%(sum(js)/len(js),sum(jo)/len(jo)))
n1=sum(len(r1[p]["readings"]) for p in r2); n2=sum(len(r2[p]["readings"]) for p in r2); print(" readings on shared papers r1",n1,"r2",n2)
# order: sequence of strategies per paper (r1)
print("\n== order (r1): strategy sequences")
pos=C.defaultdict(list)
for pid,p in sorted(r1.items()):
    seq=[r["strategy"] for r in sorted(p["readings"],key=lambda r:r.get("order",0))]
    L=len(seq)
    for i,k in enumerate(seq): pos[k].append(i/max(1,L-1))
    print(" ",pid," ".join(seq))
print(" mean relative position:",sorted(((k,round(sum(v)/len(v),2),len(v)) for k,v in pos.items()),key=lambda x:x[1]))
# dump other notes
json.dump({"obstacle_other":[(pid,r["obstacle_note"]) for rs in (r1,r2) for pid,p in rs.items() for r in p["readings"] if r["obstacle_kind"]=="other"],
 "new_moves":[(pid,r["move"],r["obstacle_kind"],r["concession_kind"]) for rs in (r1,r2) for pid,p in rs.items() for r in p["readings"] if r["strategy"]=="new"],
 "concession_other":[(pid,r.get("concession_note")) for rs in (r1,r2) for pid,p in rs.items() for r in p["readings"] if r["concession_kind"]=="other"]},open(S+"/others.json","w"),ensure_ascii=False,indent=0)
