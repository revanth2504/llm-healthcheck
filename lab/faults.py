"""Experiment 1: inject 20 faults into a small AI platform; record which of 8 checks notices each.
Usage: python3 faults.py <repetitions> [seed]  -> results/faults.jsonl"""
import subprocess as sp, json, time, sys, os, random, shlex
N=int(sys.argv[1]); SEED=int(sys.argv[2]) if len(sys.argv)>2 else 2027; D=os.path.dirname(os.path.abspath(__file__)); IMG='python:3.12-slim'; ROUNDS=3; TAR='/tmp/py-image.tar'
def sh(*a,check=True):
    r=sp.run(a,capture_output=True,text=True,timeout=180)
    if check and r.returncode: raise RuntimeError(' '.join(a)[:200]+'\n'+r.stderr)
    return r.stdout
def x(c,check=True): return sh('docker','exec','host1','sh','-c',c,check=check)
NAMES=['chat-a','chat-b','embed','gateway']; PORT={'gateway':8000,'chat-a':8001,'chat-b':8002,'embed':8003}
U='http://host1.test:'; ROUTES={'text':[U+'8001',U+'8002'],'embed':[U+'8003']}
BASE={'chat-a':dict(ROLE='model',MODEL='llama3.2:3b',SERVED_NAME='chat-v1'),'chat-b':dict(ROLE='model',MODEL='llama3.2:3b',SERVED_NAME='chat-v1'),'embed':dict(ROLE='model',MODEL='nomic-embed-text',SERVED_NAME='embed-v1'),
 'gateway':dict(ROLE='gateway',KEY='test-key',CERT='/exp/good.pem',ROUTES=json.dumps(ROUTES))}
def up(name,publish=True,**env):
    x(f'docker rm -f {name} >/dev/null 2>&1',check=False); e={**BASE[name],**env}; s='https' if name=='gateway' else 'http'
    hc=f"python -c \"import urllib.request as u,ssl;u.urlopen('{s}://127.0.0.1:8080/health',timeout=2"+(",context=ssl._create_unverified_context()" if s=='https' else '')+")\""
    x(' '.join(['docker run -d --restart unless-stopped --network appnet --name',name,'-v /exp:/exp:ro --add-host host1.test:172.31.77.10 --add-host host.docker.internal:'+OLL,*(f'-e {k}={shlex.quote(v)}' for k,v in e.items()),
      '--health-cmd',shlex.quote(hc),'--health-interval 2s --health-timeout 2s --health-retries 2',f'-p {PORT[name]}:8080' if publish else '',IMG,'python -u /exp/svc.py']))
both=lambda **e:[up(n,**e) for n in('chat-a','chat-b')]
BAD={**ROUTES,'embed':['http://embed-host.invalid:8003']}
FAULTS={
 'stopped':lambda:x('docker stop -t 1 embed'),'frozen':lambda:x('docker pause embed'),'port_missing':lambda:up('embed',publish=False),'loopback_only':lambda:up('embed',BIND='127.0.0.1'),
 'network_detached':lambda:x('docker network disconnect appnet embed'),'gateway_stopped':lambda:x('docker stop -t 1 gateway'),'bad_upstream_name':lambda:up('gateway',ROUTES=json.dumps(BAD)),
 'key_changed':lambda:up('gateway',KEY='rotated-key'),'certificate_expired':lambda:up('gateway',CERT='/exp/expired.pem'),
 'wrong_model':lambda:both(MODEL='llama3.1:8b',SERVED_NAME='chat-v2'),'wrong_model_same_name':lambda:both(MODEL='llama3.1:8b'),
 'embedding_size':lambda:up('embed',MODEL='mxbai-embed-large'),'embedding_space':lambda:up('embed',FAULT='other_space'),
 'inference_hangs':lambda:both(FAULT='hang'),'empty_answer':lambda:both(FAULT='empty'),'garbled_answer':lambda:both(FAULT='garbled'),'slow_answer':lambda:both(FAULT='slow'),
 'replica_lost':lambda:x('docker stop -t 1 chat-b'),'replica_wrong_model':lambda:up('chat-b',MODEL='llama3.1:8b',SERVED_NAME='chat-v2'),'short_context':lambda:both(FAULT='short_context'),'none':lambda:None}
def checks():
    ins={c['Name'][1:]:c for c in json.loads(x('docker inspect '+' '.join(NAMES)))}
    r=dict(runtime=[n for n in NAMES if ins[n]['State']['Status']!='running'],health=[n for n in NAMES if (ins[n]['State'].get('Health') or {}).get('Status')!='healthy'],
           ports=[n for n in NAMES if not any((ins[n]['NetworkSettings']['Ports'] or {}).values())])
    return {**r,**json.loads(sh('docker','exec','client','python','/exp/probe.py'))}
CH=['runtime','health','ports','tcp','direct','status','verified','extended']; bad=lambda r:[c for c in CH if r[c]]
def clean(all_=True):
    for n in NAMES: up(n)
    for _ in range(12):
        time.sleep(2); r=checks()
        if not bad(r): return
    raise RuntimeError('baseline not clean: '+json.dumps(r))
# ---- build the test bed: host1 is a whole Docker host, client is a separate machine
for c in('host1','client'): sh('docker','rm','-fv',c,check=False)
sh('docker','network','rm','finet',check=False); sh('docker','network','create','--subnet','172.31.77.0/24','finet')
sh('docker','save',IMG,'-o',TAR)
sh('docker','run','-d','--privileged','--name','host1','--network','finet','--ip','172.31.77.10','--tmpfs','/run','docker:28-dind','dockerd','--host=unix:///var/run/docker.sock')
sh('docker','run','-d','--name','client','--network','finet','--ip','172.31.77.20','--add-host','gateway.test:172.31.77.10',IMG,'sleep','infinity')
for _ in range(60):
    if sp.run(['docker','exec','host1','docker','info'],capture_output=True).returncode==0: break
    time.sleep(.5)
OLL=sh('docker','exec','client','python','-c','import socket;print(socket.getaddrinfo("host.docker.internal",0,socket.AF_INET)[0][4][0])').strip()
sh('docker','exec','client','sh','-c',r'''mkdir -p /exp && cd /exp && openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out good.pem -days 30 -subj /CN=gateway.test -addext subjectAltName=DNS:gateway.test -addext basicConstraints=critical,CA:TRUE 2>/dev/null
mkdir -p ca && : > ca/index.txt && echo 01 > ca/serial && printf '[ca]\ndefault_ca=d\n[d]\ndir=ca\ndatabase=ca/index.txt\nnew_certs_dir=ca\nserial=ca/serial\ndefault_md=sha256\npolicy=p\nx509_extensions=e\n[p]\ncommonName=supplied\n[e]\nsubjectAltName=DNS:gateway.test\nbasicConstraints=critical,CA:TRUE\n' > ca.cnf
openssl req -new -key key.pem -subj /CN=gateway.test -out r.csr && openssl ca -batch -config ca.cnf -selfsign -keyfile key.pem -in r.csr -startdate 20260101000000Z -enddate 20260201000000Z -out expired.pem -notext 2>/dev/null; test -s expired.pem''')
for f in('svc.py','probe.py'): sh('docker','cp',f'{D}/{f}',f'client:/exp/{f}')
sh('docker','cp','client:/exp','/tmp/exp-share'); sh('docker','cp','/tmp/exp-share/.','host1:/exp'); sh('rm','-rf','/tmp/exp-share')
sh('docker','cp',TAR,'host1:/py.tar'); x('docker load -q -i /py.tar && rm /py.tar; docker network create appnet')
for n in NAMES: up(n)
time.sleep(5); [sh('docker','exec','client','python','/exp/probe.py','--save') for _ in range(2)]; clean()
plan=[f for f in FAULTS for _ in range(N*(4 if f=='none' else 1))]; random.Random(SEED).shuffle(plan)
os.makedirs(D+'/results',exist_ok=True); t0=time.time()
with open(D+'/results/faults.jsonl','w') as out:
    for i,f in enumerate(plan):
        FAULTS[f](); time.sleep(9)
        for rnd in range(ROUNDS):
            r=checks(); out.write(json.dumps(dict(run=i,fault=f,round=rnd,t=round(time.time()-t0),**r))+'\n'); out.flush()
            print(f'{i+1}/{len(plan)}',f,rnd,round(time.time()-t0),','.join(bad(r)) or '-',r['info'].get('chat_s'),flush=True)
        if f!='none': clean()
for c in('host1','client'): sh('docker','rm','-fv',c)
sh('docker','network','rm','finet')
