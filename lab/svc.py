"""One small server, two roles. ROLE=model wraps a real model (Ollama) behind an OpenAI-style API. ROLE=gateway routes to replicas."""
import json, os, ssl, time, random, urllib.request as u
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
E=os.environ.get; ROLE=E('ROLE'); MODEL=E('MODEL',''); NAME=E('SERVED_NAME') or MODEL; FAULT=E('FAULT',''); OLLAMA='http://host.docker.internal:11434'
OPTS={'temperature':0,'seed':1,'num_ctx':2048}
if FAULT=='garbled': OPTS.update(temperature=6.0,top_k=0,top_p=1.0,min_p=0.0)
if FAULT=='short_context': OPTS['num_ctx']=64
def post(url,body,timeout):
    with u.urlopen(u.Request(url,json.dumps(body).encode(),{'content-type':'application/json'}),timeout=timeout) as r: return json.load(r)
ROUTES=json.loads(E('ROUTES','{}'))
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(s,*a): pass
    def out(s,code,obj):
        b=json.dumps(obj).encode(); s.send_response(code); s.send_header('content-type','application/json'); s.send_header('content-length',str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_GET(s): s.out(200,{'status':'ok'}) if s.path=='/health' else s.out(404,{})
    def do_POST(s):
        b=json.loads(s.rfile.read(int(s.headers['content-length'])))
        try: s.model(b) if ROLE=='model' else s.gateway(b)
        except BrokenPipeError: pass
        except Exception as e: s.out(502,{'error':type(e).__name__})
    def model(s,b):
        if FAULT=='hang': time.sleep(60)
        if FAULT=='slow': time.sleep(5.5)
        if 'embeddings' in s.path:
            v=post(OLLAMA+'/api/embed',{'model':MODEL,'input':b['input'],'keep_alive':'10m'},30)['embeddings'][0]
            if FAULT=='other_space': v=v[::-1]
            return s.out(200,{'model':NAME,'data':[{'embedding':v}]})
        t=post(OLLAMA+'/api/chat',{'model':MODEL,'messages':b['messages'],'stream':False,'keep_alive':'10m','options':{**OPTS,'num_predict':b.get('max_tokens',30)}},30)['message']['content']
        s.out(200,{'model':NAME,'choices':[{'message':{'role':'assistant','content':'' if FAULT=='empty' else t}}]})
    def gateway(s,b):
        if s.headers.get('authorization')!='Bearer '+E('KEY',''): return s.out(401,{'error':'key'})
        ups=random.sample(ROUTES[b['model']],len(ROUTES[b['model']])); err=None   # random replica, then the others
        for url in ups:
            try: return s.out(200,post(url+s.path,b,7))
            except Exception as e: err=e
        s.out(502,{'error':type(err).__name__})
srv=ThreadingHTTPServer((E('BIND','0.0.0.0'),8080),H); srv.daemon_threads=True
if E('CERT'):
    c=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(E('CERT'),'/exp/key.pem'); srv.socket=c.wrap_socket(srv.socket,server_side=True,do_handshake_on_connect=False)
srv.serve_forever()
