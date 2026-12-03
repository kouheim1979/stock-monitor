import os,json,urllib.request,urllib.error,secrets,hmac
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
ROOT=Path(__file__).parent
HOST=os.environ.get("RENDER_EXTERNAL_HOSTNAME","")
PORT=int(os.environ.get("PORT","10000"))
TOKEN=secrets.token_urlsafe(32)
BASE="https://openrouter.ai/api/v1/"
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args): pass
 def send(self,status,obj,kind="application/json; charset=utf-8"):
  b=obj if isinstance(obj,bytes) else json.dumps(obj,ensure_ascii=False).encode()
  self.send_response(status); self.send_header("Content-Type",kind); self.send_header("Content-Length",str(len(b))); self.send_header("Cache-Control","no-store"); self.send_header("X-Content-Type-Options","nosniff"); self.send_header("Referrer-Policy","no-referrer"); self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"); self.end_headers()
  try: self.wfile.write(b)
  except (BrokenPipeError,ConnectionResetError): pass
 def do_GET(self):
  if self.path=="/health": return self.send(200,{"ok":True})
  if self.path=="/": return self.send(200,(ROOT/"index.html").read_text(encoding="utf-8").replace("__TOKEN__",TOKEN).encode(),"text/html; charset=utf-8")
  if self.path=="/api/models": return self.upstream("models")
  self.send(404,{"error":"Not found"})
 def do_POST(self):
  origin="https://"+HOST if HOST else "http://localhost:"+str(PORT)
  if self.path!="/api/chat" or self.headers.get("Origin")!=origin or not hmac.compare_digest(self.headers.get("X-Relay-Session",""),TOKEN): return self.send(403,{"error":"Invalid origin or session. Reload the page."})
  try:
   n=int(self.headers.get("Content-Length","0"))
   if not 0<n<=300000: raise ValueError()
   d=json.loads(self.rfile.read(n)); key=d["key"]; model=d["model"]; messages=d["messages"]; cap=int(d["max_completion_tokens"])
   if not isinstance(key,str) or not 1<=len(key)<=500 or not key.isascii() or any(c.isspace() for c in key): raise ValueError()
   if not isinstance(model,str) or not model.startswith(("openai/","anthropic/")) or not 128<=cap<=8192 or not isinstance(messages,list) or len(messages)!=2 or [m["role"] for m in messages]!=["system","user"] or any(not isinstance(m["content"],str) for m in messages): raise ValueError()
  except (ValueError,KeyError,TypeError,AttributeError): return self.send(400,{"error":"入力内容を確認してください"})
  return self.upstream("chat/completions",{"model":model,"messages":messages,"max_completion_tokens":cap,"stream":False,"provider":{"allow_fallbacks":False,"require_parameters":True}},key)
 def upstream(self,path,data=None,key=""):
  headers={"Accept":"application/json","Content-Type":"application/json"}
  if key: headers["Authorization"]="Bearer "+key
  try:
   req=urllib.request.Request(BASE+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
   with urllib.request.urlopen(req,timeout=180) as r: self.send(r.status,r.read())
  except urllib.error.HTTPError as e: self.send(e.code,{"error":"OpenRouter API HTTP "+str(e.code)+"。キー・残高・モデルを確認してください。"})
  except Exception: self.send(502,{"error":"OpenRouterへの通信に失敗しました"})
if __name__=="__main__":
 print("AI Relay listening on",PORT,flush=True)
 ThreadingHTTPServer(("0.0.0.0",PORT),Handler).serve_forever()
