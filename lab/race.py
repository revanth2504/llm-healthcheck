"""Experiment 2: when a server's address arrives late at boot, what happens to a container bound to it?
A nested Docker host is restarted. Its address appears only after Docker is up. Tries 4 Docker versions x 3 kinds of shutdown x 2 network types,
then the two preventive settings. Usage: python3 race.py  -> results/race.csv"""
import subprocess as sp, json, time, csv, os, shlex
IMG='python:3.12-slim'; D=os.path.dirname(os.path.abspath(__file__)); TAR='/tmp/py-image.tar'
def sh(*a,check=True):
    r=sp.run(a,capture_output=True,text=True,timeout=180)
    if check and r.returncode: raise RuntimeError(' '.join(a)[:200]+r.stderr)
    return r
def x(c,check=True): return sh('docker','exec','race','sh','-c',c,check=check)
def ready():
    for _ in range(120):
        if x('docker info >/dev/null 2>&1',False).returncode==0: return
        time.sleep(.5)
    raise RuntimeError('docker did not start')
ADDR='ip link add lan0 type dummy; ip link set lan0 up; ip addr add 10.77.0.5/24 dev lan0'
HC='python -c "import urllib.request as u;u.urlopen(\'http://127.0.0.1:8080\',timeout=2)"'
def create(name,port,net): x(f'docker run -d --name {name} --network {net} --restart unless-stopped --health-cmd {shlex.quote(HC)} --health-interval 1s -p {port}:8080 {IMG} python -m http.server 8080')
def observe(name,p):
    i=json.loads(x(f'docker inspect {name}').stdout)[0]; s=i['State']
    return dict(status=s['Status'],health=(s.get('Health') or {}).get('Status',''),port_published=any((i['NetworkSettings']['Ports'] or {}).values()),reachable=x(f'wget -q -T 2 -O /dev/null http://10.77.0.5:{p}',False).returncode==0,error=s['Error'][:120])
sh('docker','save',IMG,'-o',TAR); rows=[]
CASES=[(v,how,net,'none') for v in('26','27','28','29') for how in('graceful','killed','twice') for net in('bridge','appnet')]+[(v,'graceful',net,fix) for v in('26','27','28','29') for net in('bridge','appnet') for fix in('early_bind','wait_for_address')]
for v,how,net,fix in CASES:
    sh('docker','rm','-fv','race',check=False)
    wait='[ ! -e /booted ] || until ip addr show lan0 2>/dev/null | grep -q 10.77.0.5; do sleep .2; done; ' if fix=='wait_for_address' else ''
    sh('docker','run','-d','--privileged','--name','race','--tmpfs','/run',*(['--sysctl','net.ipv4.ip_nonlocal_bind=1'] if fix=='early_bind' else []),'--entrypoint','sh',f'docker:{v}-dind','-c',wait+'touch /booted; exec dockerd-entrypoint.sh dockerd --host=unix:///var/run/docker.sock')
    ready(); sh('docker','cp',TAR,'race:/py.tar'); x('docker load -q -i /py.tar; docker network create appnet; '+ADDR); ver=x("docker version --format '{{.Server.Version}}'").stdout.strip()
    create('specific','10.77.0.5:8081',net); create('all','8082',net); time.sleep(4)
    def log(stage):
        for n,p in(('specific',8081),('all',8082)): rows.append(dict(docker=ver,shutdown=how,network=net,fix=fix,stage=stage,container=n,**observe(n,p)))
        print(*list(rows[-2].values())[:10],sep=' | ',flush=True)
    log('before')
    if how=='killed': sh('docker','kill','race'); sh('docker','start','race')
    else: sh('docker','restart','race')
    if how=='twice': ready(); time.sleep(5); sh('docker','restart','race')
    if fix=='wait_for_address': time.sleep(6); x(ADDR); ready()
    else: ready(); time.sleep(6); x(ADDR)
    time.sleep(6); log('after_boot'); x('docker restart specific'); time.sleep(4); log('after_container_restart')
sh('docker','rm','-fv','race')
with open(D+'/results/race.csv','w') as f: w=csv.DictWriter(f,rows[0]); w.writeheader(); w.writerows(rows)
