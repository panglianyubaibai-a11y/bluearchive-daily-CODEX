"""Portable evidence and registry layer from the local game-learning loop."""
from __future__ import annotations
import contextlib,hashlib,json,math,os,re,time
from datetime import datetime,timezone
from pathlib import Path

SCHEMA=1


def now():
    return datetime.now(timezone.utc).isoformat()
def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()
def file_hash(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1048576),b''):h.update(block)
    return h.hexdigest()
def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def atomic(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.'+str(os.getpid())+'.tmp')
    tmp.write_bytes(json.dumps(value,ensure_ascii=False,indent=2).encode('utf-8'))
    os.replace(tmp,path)
def percentile(values,p):
    return sorted(values)[max(0,math.ceil(len(values)*p)-1)] if values else None

class Loop:
    def __init__(self,root):
        self.root=Path(root).resolve();self.home=self.root/'learning'
        self.home.mkdir(parents=True,exist_ok=True)
    def path(self,value):
        p=(self.root/value).resolve()
        try:p.relative_to(self.root)
        except ValueError:raise ValueError('Evidence outside configured workspace')
        return p
    def relative(self,path):
        return str(Path(path).resolve().relative_to(self.root)).replace('\\','/')
    @contextlib.contextmanager
    def lock(self):
        p=self.home/'registry.lock';end=time.monotonic()+3
        while True:
            try:fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY);break
            except FileExistsError:
                if time.monotonic()>end:raise RuntimeError('Learning registry busy; no state changed')
                time.sleep(.05)
        try:
            os.write(fd,str(os.getpid()).encode());os.close(fd);yield
        finally:p.unlink(missing_ok=True)
    def registry(self):
        p=self.home/'registry.json'
        return read(p) if p.exists() else {'schema':SCHEMA,'active':{},'history':[]}
    def event(self,kind,**fields):
        line={'time':now(),'event':kind,**fields}
        with (self.home/'events.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(line,ensure_ascii=False)+'\n')
    def save(self,collection,value):
        body={'schema':SCHEMA,**value};key=digest(body)[:20];p=self.home/collection/(key+'.json')
        if p.exists():
            if read(p)!=body:raise RuntimeError('Immutable artifact collision')
        else:atomic(p,body)
        return key,body
    def get(self,collection,key):
        if not isinstance(key,str) or not re.fullmatch(r'[a-f0-9]{20}',key):raise ValueError('Invalid artifact ID')
        body=read(self.home/collection/(key+'.json'))
        if digest(body)[:20]!=key:raise RuntimeError('Immutable artifact was modified: '+key)
        return body
    def evidence(self,path):
        p=self.path(path)
        if not p.is_file():raise FileNotFoundError(p)
        return {'path':self.relative(p),'sha256':file_hash(p)}
    def verify(self,evidences):
        for e in evidences:
            if file_hash(self.path(e['path']))!=e['sha256']:raise RuntimeError('Evidence changed: '+e['path'])
