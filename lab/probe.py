"""Checks made from another machine. Prints JSON: each check -> list of problems (empty = looks fine)."""
import json, socket, ssl, sys, time, math, urllib.request as u
HOST='gateway.test'; PORTS={'gateway':8000,'chat-a':8001,'chat-b':8002,'embed':8003}; GW=f'https://{HOST}:8000'
ctx=ssl.create_default_context(cafile='/exp/good.pem'); LIMIT=5.0
def call(url,body=None,timeout=16):
    q=u.Request(url,json.dumps(body).encode() if body else None,{'content-type':'application/json','authorization':'Bearer test-key'})
    with u.urlopen(q,timeout=timeout,context=ctx if url.startswith('https') else None) as r: return json.load(r)
R={k:[] for k in('tcp','direct','status','verified')}; info={}
for n,p in PORTS.items():
    try: socket.create_connection((HOST,p),3).close()
    except Exception as e: R['tcp'].append(n)
    try: call((GW if n=='gateway' else f'http://{HOST}:{p}')+'/health',timeout=3)
    except Exception as e: R['direct'].append(n)
def timed(body,path):
    t=time.time(); r=call(GW+path,body); return r,time.time()-t
try:
    r,t=timed({'model':'text','max_tokens':20,'messages':[{'role':'user','content':'What is 17 + 25? Reply with the number only.'}]},'/v1/chat/completions')
    a=r['choices'][0]['message']['content']; info.update(chat=a[:80],chat_model=r['model'],chat_s=round(t,2))
    if r['model']!='chat-v1': R['verified'].append('chat:model')
    if '42' not in a: R['verified'].append('chat:answer')
    if t>LIMIT: R['verified'].append('chat:slow')
except Exception as e: R['status'].append('chat:'+type(e).__name__); R['verified'].append('chat:failed')
try:
    r,t=timed({'model':'embed','input':'The quick brown fox.'},'/v1/embeddings'); v=r['data'][0]['embedding']; info.update(dim=len(v),embed_s=round(t,2))
    if '--save' in sys.argv: json.dump(v,open('/exp/ref.json','w'))
    ref=json.load(open('/exp/ref.json'))
    if len(v)!=len(ref): R['verified'].append('embed:size')
    else:
        c=sum(a*b for a,b in zip(v,ref))/math.sqrt(sum(a*a for a in v)*sum(a*a for a in ref)); info['cos']=round(c,4)
        if c<.99: R['verified'].append('embed:meaning')
    if t>LIMIT: R['verified'].append('embed:slow')
except Exception as e: R['status'].append('embed:'+type(e).__name__); R['verified'].append('embed:failed')
# Extended check, added after the pilot: each replica separately, a fixed answer compared with a stored one, and a long prompt
R['extended']=list(R['verified']); refs=json.load(open('/exp/answers.json')) if '--save' not in sys.argv else {}
WORDS='The storm passed over the quiet harbor and the boats came home before dark. '*45
TESTS={'fingerprint':'Describe a lighthouse in exactly two sentences.','long':'Remember this code word: MAPLE. '+WORDS+'What was the code word? Reply with that word only.'}
for n in ('chat-a','chat-b'):
    for k,q in TESTS.items():
        try:
            r=call(f'http://{HOST}:{PORTS[n]}/v1/chat/completions',{'model':'text','max_tokens':60,'messages':[{'role':'user','content':q}]},10); a=r['choices'][0]['message']['content']
            if r['model']!='chat-v1': R['extended'].append(n+':model')
            if '--save' in sys.argv: refs[k]=a
            elif k=='fingerprint' and a!=refs[k]: R['extended'].append(n+':fingerprint')
            if k=='long' and 'MAPLE' not in a.upper(): R['extended'].append(n+':long')
        except Exception as e: R['extended'].append(n+':'+type(e).__name__); break
if '--save' in sys.argv: json.dump(refs,open('/exp/answers.json','w'))
print(json.dumps({**R,'info':info}))
