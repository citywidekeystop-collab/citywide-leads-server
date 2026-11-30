import os, sqlite3, secrets, json, hmac, hashlib, time, re
from html import escape
from urllib.request import Request, urlopen
from threading import Lock
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from http.cookies import SimpleCookie
from pathlib import Path
ROOT=Path(__file__).parent
DB = Path(os.getenv('DB_PATH', str(ROOT / 'venue.db')))
if os.getenv('RENDER') == 'true':
 disk = Path('/var/data')
 if not disk.is_mount() or not DB.resolve().is_relative_to(disk):
  raise SystemExit('Mount a persistent disk at /var/data and set DB_PATH=/var/data/venue.db')
 os.environ['HTTPS_ONLY'] = '1'
PASSWORD=os.environ.get('OWNER_PASSWORD','')
if len(PASSWORD)<12: raise SystemExit('Set OWNER_PASSWORD to at least 12 characters')
def db():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
with db() as c:
 c.executescript('CREATE TABLE IF NOT EXISTS records(id INTEGER PRIMARY KEY,name TEXT,date TEXT,amount REAL,status TEXT,details TEXT); CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,thread TEXT,role TEXT,body TEXT); CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,expires INTEGER);')
 if 'source' not in {column['name'] for column in c.execute('PRAGMA table_info(records)')}:
  c.execute("ALTER TABLE records ADD COLUMN source TEXT NOT NULL DEFAULT 'venue'")
with db() as c:
 c.execute('CREATE TABLE IF NOT EXISTS pricing_versions(id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP, items TEXT NOT NULL)')
with db() as c:
 c.execute('CREATE TABLE IF NOT EXISTS pricing_migrations(name TEXT PRIMARY KEY)')
 if not c.execute("SELECT 1 FROM pricing_migrations WHERE name='original_rates_v1'").fetchone():
  existing=c.execute('SELECT items FROM pricing_versions ORDER BY id DESC LIMIT 1').fetchone()
  items=json.loads(existing['items']) if existing else []
  defaults=json.loads("[{\"name\":\"Monday–Thursday, 9 AM–10 PM\",\"cents\":25000,\"category\":\"Hourly\",\"detail\":\"\",\"active\":true},{\"name\":\"Friday, any 7 hours between 9 AM and midnight\",\"cents\":130000,\"category\":\"Weekend\",\"detail\":\"\",\"active\":true},{\"name\":\"Saturday daytime, any 7 hours within published 9 AM–5 PM window\",\"cents\":150000,\"category\":\"Weekend\",\"detail\":\"\",\"active\":true},{\"name\":\"Saturday evening, 6 PM–midnight\",\"cents\":150000,\"category\":\"Weekend\",\"detail\":\"\",\"active\":true},{\"name\":\"Saturday full day, 9 AM–midnight; 6-hour minimum\",\"cents\":30000,\"category\":\"Hourly\",\"detail\":\"\",\"active\":true},{\"name\":\"Sunday, any 7 hours between 9 AM and 10 PM\",\"cents\":150000,\"category\":\"Weekend\",\"detail\":\"\",\"active\":true},{\"name\":\"Children’s party, age 10 and under; Sat/Sun 11 AM–4 PM\",\"cents\":100000,\"category\":\"Package\",\"detail\":\"\",\"active\":true},{\"name\":\"Small business / corporate rental\",\"cents\":0,\"category\":\"Quote\",\"detail\":\"\",\"active\":true},{\"name\":\"10-foot organic balloon arch with backdrop panel\",\"cents\":45000,\"category\":\"Add-on\",\"detail\":\"\",\"active\":true},{\"name\":\"Clear Chavious chair with cushion\",\"cents\":500,\"category\":\"Add-on\",\"detail\":\"\",\"active\":true},{\"name\":\"Pre-styled decorative centerpiece\",\"cents\":4000,\"category\":\"Add-on\",\"detail\":\"\",\"active\":true},{\"name\":\"Bluetooth speaker\",\"cents\":10000,\"category\":\"Add-on\",\"detail\":\"\",\"active\":true},{\"name\":\"Red carpet\",\"cents\":5000,\"category\":\"Add-on\",\"detail\":\"\",\"active\":true},{\"name\":\"Sofa or throne chair (black, pink or ivory)\",\"cents\":10000,\"category\":\"Add-on\",\"detail\":\"\",\"active\":true},{\"name\":\"Black or white linen\",\"cents\":1000,\"category\":\"Add-on\",\"detail\":\"\",\"active\":true},{\"name\":\"Special linen color\",\"cents\":1500,\"category\":\"Add-on\",\"detail\":\"\",\"active\":true}]")
  names={i['name'].strip().casefold() for i in items}
  items=[i for i in defaults if i['name'].casefold() not in names]+items
  c.execute('INSERT INTO pricing_versions(items) VALUES(?)',(json.dumps(items),))
  c.execute("INSERT INTO pricing_migrations VALUES('original_rates_v1')")
with db() as c:
 c.execute("CREATE TABLE IF NOT EXISTS operations (id INTEGER PRIMARY KEY, org TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, due_date TEXT NOT NULL DEFAULT '', amount REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'Open', notes TEXT NOT NULL DEFAULT '', created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
 c.execute("CREATE TABLE IF NOT EXISTS followups (id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL, org TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, customer_name TEXT NOT NULL, email TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', due_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Pending', message_draft TEXT NOT NULL DEFAULT '', created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
 c.execute("CREATE TABLE IF NOT EXISTS owner_workspace (org TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(org,kind))")
def workspace(c):
 result={}
 for row in c.execute('SELECT org,kind,value,updated FROM owner_workspace'):
  result.setdefault(row['org'],{})[row['kind']]={'value':json.loads(row['value']),'updated':row['updated']}
 return result
def put_workspace(c,org,kind,value):
 c.execute('INSERT INTO owner_workspace(org,kind,value) VALUES(?,?,?) ON CONFLICT(org,kind) DO UPDATE SET value=excluded.value,updated=CURRENT_TIMESTAMP',(org,kind,json.dumps(value)))
def clean_workspace(value,limits):
 assert isinstance(value,dict) and set(value)<=set(limits)
 result={}
 for key,limit in limits.items():
  field=value.get(key,'')
  assert isinstance(field,str) and len(field)<=limit
  result[key]=field.strip()
 return result
def prices(c):
 r=c.execute('SELECT items FROM pricing_versions ORDER BY id DESC LIMIT 1').fetchone()
 return json.loads(r['items']) if r else []
WEATHER_CACHE={'data':None,'expires':0}
WEATHER_LOCK=Lock()
def nws_json(url):
 if not url.startswith('https://api.weather.gov/'): raise ValueError('Invalid weather endpoint')
 request=Request(url,headers={'User-Agent':'Empty Spaces Owner Portal (info@emptyspacesevents.com)','Accept':'application/geo+json'})
 with urlopen(request,timeout=5) as response:
  return json.load(response)
def local_weather():
 with WEATHER_LOCK:
  if time.time()<WEATHER_CACHE['expires']: return WEATHER_CACHE['data']
  try:
   point=nws_json('https://api.weather.gov/points/39.3201,-76.5155')
   forecast=nws_json(point['properties']['forecastHourly'])
   period=forecast['properties']['periods'][0]
   data={'location':'Rosedale, MD','temperature':period['temperature'],'unit':period['temperatureUnit'],'summary':period['shortForecast'],'is_daytime':period['isDaytime'],'forecast_time':period['startTime'],'source':'National Weather Service','stale':False}
   WEATHER_CACHE.update(data=data,expires=time.time()+900)
  except Exception:
   old=WEATHER_CACHE['data']
   data=dict(old,stale=True) if old and 'temperature' in old else {'location':'Rosedale, MD','unavailable':True}
   WEATHER_CACHE.update(data=data,expires=time.time()+120)
  return data
class H(BaseHTTPRequestHandler):
 def send(self,obj,status=200,headers=None):
  b=json.dumps(obj).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff');
  for k,v in (headers or {}).items(): self.send_header(k,v)
  self.end_headers(); self.wfile.write(b)
 def auth(self):
  try: t=SimpleCookie(self.headers.get('Cookie',''))['owner'].value
  except Exception: return False
  with db() as c: return bool(c.execute('SELECT 1 FROM sessions WHERE token=? AND expires>?',(hashlib.sha256(t.encode()).hexdigest(),time.time())).fetchone())
 def file(self,name):
  b=(ROOT/name).read_bytes()
  org={'index.html':'venue','nonprofit.html':'nonprofit'}.get(name)
  if org:
   with db() as c:
    saved=c.execute("SELECT value FROM owner_workspace WHERE org=? AND kind='published_seo'",(org,)).fetchone()
   if saved:
    fields=json.loads(saved['value'])
    page=b.decode('utf-8')
    title=escape(fields['title']); description=escape(fields['description'],quote=True)
    page=re.sub(r'<title\b[^>]*>.*?</title>',lambda m:'<title>'+title+'</title>',page,count=1,flags=re.I|re.S)
    pattern=r'<meta\b(?=[^>]*\bname\s*=\s*["\']description["\'])[^>]*>'
    tag='<meta name="description" content="'+description+'">'
    if re.search(pattern,page,re.I): page=re.sub(pattern,lambda m:tag,page,count=1,flags=re.I)
    else: page=re.sub(r'</head>',lambda m:tag+m.group(0),page,count=1,flags=re.I)
    b=page.encode('utf-8')
  self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(b)
 def do_GET(self):
  p=self.path.split('?')[0]
  if p=='/nonprofit/': return self.file('nonprofit.html')
  if p=='/nonprofit/logo.jpg':
   logo=(ROOT/'hub-logo.jpg').read_bytes()
   self.send_response(200)
   self.send_header('Content-Type','image/jpeg')
   self.end_headers()
   return self.wfile.write(logo)
  if p=='/': return self.file('index.html')
  if p=='/pricing/': return self.file('pricing.html')
  if p=='/api/pricing':
   with db() as c: return self.send({'items':[i for i in prices(c) if i['active']]},headers={'Access-Control-Allow-Origin':'https://empty-spaces-nln.onrender.com'})
  if p=='/api/weather' and self.auth(): return self.send(local_weather())
  if p=='/api/pricing-owner' and self.auth():
   with db() as c: return self.send({'items':prices(c)})
  if p=='/api/pricing-history' and self.auth():
   with db() as c: return self.send([dict(r) for r in c.execute('SELECT id,created,items FROM pricing_versions ORDER BY id DESC LIMIT 30')])
  if p in ('/owner','/dashboard/'): return self.file('dashboard.html' if self.auth() else 'login.html')
  with db() as c:
   if p=='/api/owner' and self.auth(): return self.send({'records':[dict(r) for r in c.execute('SELECT * FROM records ORDER BY id')],'messages':[dict(r) for r in c.execute('SELECT * FROM messages ORDER BY id')],'operations':[dict(r) for r in c.execute('SELECT * FROM operations ORDER BY due_date,id')],'followups':[dict(r) for r in c.execute('SELECT * FROM followups ORDER BY due_at,id')],'workspace':workspace(c)})
   if p.startswith('/api/chat/'):
    t=p.rsplit('/',1)[1]; return self.send([dict(r) for r in c.execute('SELECT role,body FROM messages WHERE thread=? ORDER BY id',(t,))])
  return self.send({'error':'Not found or unauthorized'},404)
 def do_POST(self):
  try:
   n=int(self.headers.get('Content-Length',0)); assert 0<n<=20000; assert self.headers.get('Content-Type','').startswith('application/json'); d=json.loads(self.rfile.read(n)); assert isinstance(d,dict)
  except Exception: return self.send({'error':'Invalid request'},400)
  p=self.path
  if p=='/api/login':
   if not hmac.compare_digest(str(d.get('password','')),PASSWORD): time.sleep(1); return self.send({'error':'Invalid password'},403)
   t=secrets.token_urlsafe(32)
   with db() as c: c.execute('INSERT INTO sessions VALUES(?,?)',(hashlib.sha256(t.encode()).hexdigest(),int(time.time()+28800)))
   return self.send({'ok':True},headers={'Set-Cookie':'owner='+t+'; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800'+('; Secure' if os.getenv('HTTPS_ONLY')=='1' else '')})
  try:
   with db() as c:
    if p=='/api/ops' and self.auth():
     org=d.get('org'); kind=d.get('kind'); title=str(d.get('title','')).strip(); due_date=str(d.get('due_date',''))[:20]; amount=float(d.get('amount',0)); status=d.get('status','Open'); notes=str(d.get('notes','')).strip()
     assert org in ('venue','nonprofit') and kind in ('booking','task','quote','payment','floorplan','review','notification','vendor','staff')
     assert 0<len(title)<=140 and 0<=amount<=1000000 and len(notes)<=2000 and status in ('Open','In progress','Complete','Confirmed','Paid','Cancelled')
     c.execute('INSERT INTO operations(org,kind,title,due_date,amount,status,notes) VALUES(?,?,?,?,?,?,?)',(org,kind,title,due_date,amount,status,notes))
    elif p=='/api/ops-status' and self.auth():
     assert d['status'] in ('Open','In progress','Complete','Confirmed','Paid','Cancelled')
     c.execute('UPDATE operations SET status=? WHERE id=? AND org=?',(d['status'],int(d['id']),d['org']))
    elif p=='/api/followup-status' and self.auth():
     assert d['status'] in ('Pending','Completed','Cancelled')
     c.execute('UPDATE followups SET status=? WHERE id=? AND org=?',(d['status'],int(d['id']),d['org']))
    elif p=='/api/workspace' and self.auth():
     org=d.get('org'); kind=d.get('kind')
     assert org in ('venue','nonprofit')
     if kind=='profile':
      value=clean_workspace(d['value'],{'business_name':120,'email':160,'phone':60,'hours':200,'timezone':80})
     elif kind=='website_draft':
      value=clean_workspace(d['value'],{'title':70,'description':170,'heading':150,'intro':2500,'announcement':500,'photo_notes':1000})
     elif kind=='published_seo':
      value=clean_workspace(d['value'],{'title':70,'description':170})
      assert value['title'] and value['description']
     else: return self.send({'error':'Invalid workspace type'},400)
     put_workspace(c,org,kind,value)
    elif p=='/api/pricing' and self.auth():
     items=d['items']
     assert isinstance(items,list) and len(items)<=40
     clean=[]
     for item in items:
      name=item['name'].strip(); category=item['category']; cents=item['cents']; detail=item['detail'].strip()
      assert 0<len(name)<=100 and len(detail)<=200 and category in ['Package','Hourly','Weekday','Weekend','Deposit','Fee','Promotion','Add-on','Quote'] and type(cents) is int and 0<=cents<=100000000 and type(item['active']) is bool
      clean.append(dict(name=name,category=category,cents=cents,detail=detail,active=item['active']))
     c.execute('INSERT INTO pricing_versions(items) VALUES(?)',(json.dumps(clean),))
    elif p=='/api/inquiry' or (p=='/api/record' and self.auth()):
     name=str(d.get('name','')).strip(); assert 0<len(name)<=200; amount=float(d.get('amount',0)); assert 0<=amount<=1000000
     source=d.get('source','venue')
     if source not in ('venue','nonprofit'): return self.send({'error':'Invalid source'},400)
     c.execute('INSERT INTO records(name,date,amount,status,details,source) VALUES(?,?,?,?,?,?)',(name,str(d.get('date',''))[:20],amount,'New inquiry',json.dumps(d)[:12000],source))
     record_id=c.execute('SELECT last_insert_rowid()').fetchone()[0]
     from datetime import datetime, timedelta, timezone
     now=datetime.now(timezone.utc)
     email=str(d.get('email','')).strip()[:160]; phone=str(d.get('phone','')).strip()[:60]
     due=(now+timedelta(hours=24)).isoformat(timespec='minutes')
     draft='Thanks for reaching out to '+('Event & Gathering Hub' if source=='nonprofit' else 'Empty Spaces')+'. We wanted to follow up on your inquiry. Would you like help with next steps?'
     c.execute('INSERT INTO followups(record_id,org,kind,title,customer_name,email,phone,due_at,message_draft) VALUES(?,?,?,?,?,?,?,?,?)',(record_id,source,'inquiry','24-hour inquiry check-in',name,email,phone,due,draft))
     event_date=str(d.get('date','')).strip()
     try:
      event=datetime.strptime(event_date,'%Y-%m-%d').replace(tzinfo=timezone.utc)
      if event.date()>now.date():
       for kind,title,when,msg in [('event_reminder','2-day event reminder',event-timedelta(days=2),'Your event is coming up soon. Please contact us if you have any final questions.'),('post_event','Post-event thank-you',event+timedelta(days=1),'Thank you for choosing us. We hope your event went wonderfully. Would you consider sharing a review?')]:
        if when>now:
         c.execute('INSERT INTO followups(record_id,org,kind,title,customer_name,email,phone,due_at,message_draft) VALUES(?,?,?,?,?,?,?,?,?)',(record_id,source,kind,title,name,email,phone,when.isoformat(timespec='minutes'),msg)) 
     except ValueError: pass
    elif p=='/api/status' and self.auth():
     assert d['status'] in ['New inquiry','Confirmed','Completed','Cancelled']; c.execute('UPDATE records SET status=? WHERE id=?',(d['status'],int(d['id'])))
    elif p=='/api/chat' or (p=='/api/reply' and self.auth()):
     t=str(d.get('thread','')); body=str(d.get('body','')).strip(); assert len(t)==64 and all(x in '0123456789abcdef' for x in t); assert 0<len(body)<=2000
     c.execute('INSERT INTO messages(thread,role,body) VALUES(?,?,?)',(t,'owner' if p=='/api/reply' else 'customer',body))
    elif p=='/api/logout' and self.auth():
     t=SimpleCookie(self.headers['Cookie'])['owner'].value; c.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(t.encode()).hexdigest(),)); return self.send({'ok':True},headers={'Set-Cookie':'owner=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict'})
    else: return self.send({'error':'Unauthorized or unknown route'},403)
   return self.send({'ok':True})
  except (ValueError,KeyError,AssertionError,TypeError): return self.send({'error':'Invalid fields'},400)
if __name__=='__main__': ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8000'))),H).serve_forever()
