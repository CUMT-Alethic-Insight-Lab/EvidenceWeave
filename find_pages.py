"""Read-only local search. Rows are one page each. No server, no network."""
import argparse
import hashlib
import json
import re
import sqlite3
import os
from pathlib import Path


def pages(path):
    with path.open(encoding='utf-8-sig') as source:
        return [json.loads(line) for line in source if line.strip()]


def keywords(rows, query, limit=30):
    """Build a throwaway FTS5 index. The paper collection remains read-only."""
    terms = list(dict.fromkeys(re.findall(r'\w+(?:\.\d+)?',query.lower())))[:36]
    if not terms:
        return []
    db = sqlite3.connect(':memory:')
    try:
        db.execute('create virtual table t using fts5(title, body)')
        db.executemany('insert into t values(?,?)', ((x['title'],x['body']) for x in rows))
        expr = ' OR '.join('"'+s+'"' for s in terms)
        hits = db.execute('select rowid from t where t match ? order by rank limit ?', (expr,limit))
        return [i-1 for i, in hits]
    finally:
        db.close()


def semantic(rows, query, model, directory, allowed):
    """Use a local encoder and its matching page vectors. Check each group before use."""
    os.environ['HF_HUB_OFFLINE']='1'
    os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer
    from torch.nn.functional import normalize

    cuda = torch.cuda.is_available()
    device = 'cuda' if cuda else 'cpu'
    tokenizer = AutoTokenizer.from_pretrained(model,padding_side='left',local_files_only=True,trust_remote_code=False)
    encoder = AutoModel.from_pretrained(
        model, local_files_only=True, trust_remote_code=False, use_safetensors=True,
        dtype=torch.bfloat16 if cuda else torch.float32).to(device).eval()
    if query is None:
        directory.mkdir(parents=True,exist_ok=True)
        for start in range(0,len(rows),160):
            group=rows[start:start+160]
            digest=hashlib.sha256(json.dumps(group).encode()).hexdigest()
            f=directory / (str(start)+'.npz')
            if f.exists():
                with np.load(f,allow_pickle=False) as data:
                    if str(data['sig']) != digest:
                        raise ValueError(f'Use a new directory for changed pages: {start}')
                continue
            jobs, indices = [], []
            for j,x in enumerate(group):
                tokens=tokenizer(x['body'],add_special_tokens=False)['input_ids']
                for t in range(0,max(1,len(tokens)),800):
                    jobs.append(x['title'][:140]+'\\n'+tokenizer.decode(tokens[t:t+950]))
                    indices.append(start+j)
                    if t+950>=len(tokens):
                        break
            order=sorted(range(len(jobs)),key=lambda i:len(jobs[i]))
            vectors=np.zeros((len(jobs),encoder.config.hidden_size),dtype=np.float32)
            for offset in range(0,len(jobs),8):
                pick=order[offset:offset+8]
                inputs=tokenizer([jobs[i] for i in pick],padding=True,truncation=True,
                                 max_length=1344,return_tensors='pt').to(device)
                with torch.inference_mode():
                    vectors[pick]=normalize(encoder(**inputs).last_hidden_state[:,-1].float(),dim=1).cpu().numpy()
            with f.open('xb') as h:
                np.savez(h,sig=digest,idx=indices,v=vectors)
        return []
    text = ('Instruct: Given a research question, retrieve passages from academic papers '
            'that contain evidence to answer the question.\nQuery: '+query)
    inputs = tokenizer(text,return_tensors='pt',truncation=True,max_length=1344).to(device)
    with torch.inference_mode():
        v = normalize(encoder(**inputs).last_hidden_state[:,-1].float(),dim=1)[0].cpu().numpy()
    scores = np.full(len(rows),-np.inf,dtype=np.float32)
    for start in range(0,len(rows),160):
        digest=hashlib.sha256(json.dumps(rows[start:start+160]).encode()).hexdigest()
        with np.load(directory / (str(start)+'.npz'),allow_pickle=False) as data:
            if str(data['sig']) != digest:
                raise ValueError(f'Stale embeddings at row {start}')
            np.maximum.at(scores,data['idx'],data['v']@v)
    if not np.isfinite(scores).all():
        raise ValueError('Missing or invalid vectors')
    return [int(i) for i in np.argsort(-scores) if i in allowed][:30]


def merge(first, second, query):
    weight = 2 if re.search(r'\d+\.\d+|\d+%',query) else 0.25 if re.search('[一-鿿]',query) else 1
    scores = {}
    for w, hits in ((weight,first),(1,second)):
        for rank,i in enumerate(hits,1):
            scores[i]=scores.get(i,0)+w/(10+rank)
    return sorted(scores,key=scores.get,reverse=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('corpus', type=Path)
    p.add_argument('query',nargs='?')
    p.add_argument('--encode',action='store_true')
    p.add_argument('--doc')
    p.add_argument('--model',type=Path)
    p.add_argument('--vectors',type=Path)
    args=p.parse_args()
    if bool(args.model)!=bool(args.vectors):
        p.error('Pass both --model and --vectors, or neither')
    rows=pages(args.corpus)
    if args.encode:
        if not args.model or args.query or args.doc:
            p.error('Encoding requires --model and --vectors only')
        semantic(rows,None,args.model,args.vectors,None)
        return
    if not args.query:
        p.error('Provide a query')
    keys=[i for i,x in enumerate(rows) if not args.doc or x['docid']==args.doc]
    lex=[keys[j] for j in keywords([rows[i] for i in keys],args.query)]
    dense=[]
    if args.model:
        dense=semantic(rows,args.query,args.model,args.vectors,set(keys))
        if args.doc:
            dense=[i for i in dense if rows[i]['docid']==args.doc]
    for i in merge(lex,dense,args.query)[:5]:
        x=rows[i]
        print(x['docid'],x['position'],x['title'],x['link'],sep=' | ')
        print('Context:',*(rows[j]['link'] for j in (i-1,i+1)
              if 0<=j<len(rows) and rows[j]['docid']==x['docid']))
        pos=max(0,x['body'].casefold().find(args.query.casefold())-100)
        print(x['body'][pos:pos+280])


if __name__=='__main__':
    main()
