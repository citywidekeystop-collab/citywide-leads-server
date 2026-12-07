import os, secrets, hmac, html, json
from flask import Flask, request, abort, jsonify, render_template_string, make_response
app=Flask(__name__)
app.config['MAX_CONTENT_LENGTH']=32768
CATEGORIES=['Space requests','Tour requests','Members','Partners','Volunteers','Instructors','Ambassadors','Resource assistance','Sponsorships','Messages','Newsletter','Program interests','Event registrations']
MODULES=['Events','Programs','Opportunities','Spotlights','News','Reports']
@app.after_request
def secure(r):
 r.headers['X-Content-Type-Options']='nosniff'
 r.headers['X-Frame-Options']='DENY'
 r.headers['Referrer-Policy']='no-referrer'
 r.headers['Cache-Control']='no-store'
 r.headers['X-Robots-Tag']='noindex, nofollow'
 return r
@app.get('/health')
def health():
 return jsonify(status='ok',mode='preview',submissions_enabled=False,storage_configured=False)
@app.get('/api/status')
def status():
 return jsonify(mode='preview',submissions_enabled=False,modules=MODULES,categories=CATEGORIES)
@app.post('/api/requests')
def submit():
 return jsonify(error='Live submissions are disabled pending verified storage, privacy and staff access.'),503
@app.get('/')
@app.get('/dashboard')
def dashboard():
 return render_template_string('''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CAP Management Preview</title><style>
 body{margin:0;background:#f8f5ee;color:#123f38;font:16px system-ui}header{background:#123f38;color:#fff;padding:24px}main{max-width:1100px;margin:auto;padding:24px}h1,h2{font-family:Georgia,serif}header small{color:#e5c88a}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:12px}a.tile{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;background:#123f38;color:white;border:1px solid #c9a151;border-radius:14px;text-decoration:none;padding:20px;min-height:65px}a.tile:nth-child(even){background:#592c70}svg{color:#e5c88a;width:28px;height:28px}.notice{border:1px solid #c9a151;padding:16px;border-radius:8px}a{color:#075e66}a:focus-visible{outline:3px solid #c9a151}</style><script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js"></script></head><body><header><small>COMMUNITY ADVOCACY PROJECT</small><h1>Management dashboard</h1><span>Configuration preview · no customer data</span></header><main><p class="notice">Preview only. Live requests, editing, storage and email delivery are disabled until secure configuration and owner approval.</p><h2>Requests & applications</h2><div class="grid">{% for name in categories %}<a class="tile" href="/module/{{name|urlencode}}"><i data-lucide="inbox"></i>{{name}}</a>{% endfor %}</div><h2>Community content</h2><div class="grid">{% for name in modules %}<a class="tile" href="/module/{{name|urlencode}}"><i data-lucide="file-text"></i>{{name}}</a>{% endfor %}</div><p><a href="https://cap-community-preview.onrender.com/">Public website</a> · <a href="/health">Connection status</a></p></main><script>if(window.lucide)lucide.createIcons()</script></body></html>''',categories=CATEGORIES,modules=MODULES)
@app.get('/module/<name>')
def module(name):
 if name not in CATEGORIES+MODULES: abort(404)
 return render_template_string('<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{{name}} | CAP</title><body style="background:#f8f5ee;color:#123f38;font:16px system-ui;padding:24px"><a href="/dashboard">← Dashboard</a><h1>{{name}}</h1><p>Configuration preview. No live records are collected or displayed. Secure staff access and persistent storage must be configured before activation.</p></body></html>',name=name)

# Persistent CAP-only data layer. Live intake is deliberately fail-closed.
import psycopg
from datetime import datetime, timezone
from flask import session
from werkzeug.security import check_password_hash
from functools import wraps
from urllib.parse import urlparse
app.secret_key=os.environ.get('CAP_SESSION_SECRET') or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_SECURE=True,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax')
def db():
 return psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=5)
def init_db():
 with db() as c:
  c.execute("""CREATE TABLE IF NOT EXISTS cap_requests (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, category text NOT NULL, payload jsonb NOT NULL, state text NOT NULL DEFAULT 'new', created_at timestamptz DEFAULT now())""")
  c.execute("""CREATE TABLE IF NOT EXISTS cap_content (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, module text NOT NULL, title text NOT NULL, body text NOT NULL, published boolean DEFAULT false, updated_at timestamptz DEFAULT now())""")
  c.execute("""CREATE TABLE IF NOT EXISTS cap_rate (client_hash text NOT NULL, bucket bigint NOT NULL, hits integer NOT NULL, PRIMARY KEY(client_hash,bucket))""")
def configured():
 return all(os.environ.get(k) for k in ['DATABASE_URL','CAP_SESSION_SECRET','CAP_ADMIN_PASSWORD_HASH'])
def authorized():
 return bool(configured() and session.get('cap_staff'))
def staff(f):
 @wraps(f)
 def wrapped(*a,**kw):
  if not authorized(): abort(401)
  return f(*a,**kw)
 return wrapped
def token():
 if 'csrf' not in session: session['csrf']=secrets.token_urlsafe(32)
 return session['csrf']
def check_csrf():
 if not hmac.compare_digest(str(request.form.get('csrf','')),str(session.get('csrf','missing'))): abort(403)
def rate(scope,limit):
 import hashlib,time
 key=hmac.new(app.secret_key.encode(),(scope+':'+(request.remote_addr or 'unknown')).encode(),hashlib.sha256).hexdigest()
 with db() as c:
  b=int(time.time())//300
  c.execute('DELETE FROM cap_rate WHERE bucket < %s',(b-12,))
  n=c.execute('INSERT INTO cap_rate VALUES (%s,%s,1) ON CONFLICT(client_hash,bucket) DO UPDATE SET hits=cap_rate.hits+1 RETURNING hits',(key,b)).fetchone()[0]
 return n<=limit
@app.route('/staff/login',methods=['GET','POST'])
def login():
 if not configured(): return 'Staff authentication not configured',503
 init_db()
 if request.method=='POST':
  check_csrf()
  if not rate('login',8): abort(429)
  if check_password_hash(os.environ['CAP_ADMIN_PASSWORD_HASH'],request.form.get('password','')):
   session.clear();session['cap_staff']=True;return '<a href="/staff">Open staff dashboard</a>'
  return 'Invalid login',401
 return render_template_string('<h1>CAP Staff Login</h1><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><label>Password <input type="password" name="password" required></label><button>Sign in</button></form>',csrf=token())
@app.get('/staff')
@staff
def staff_home():
 init_db()
 with db() as c:
  counts=c.execute('SELECT category,count(*) FROM cap_requests GROUP BY category').fetchall()
 return render_template_string('<h1>CAP Staff</h1><h2>Request categories</h2>{% for cat,n in counts %}<p>{{cat}}: {{n}}</p>{% endfor %}<a href="/staff/requests">View requests</a> | <a href="/staff/content">Manage content</a><form method="post" action="/staff/logout"><input type="hidden" name="csrf" value="{{csrf}}"><button>Sign out</button></form>',counts=counts,csrf=token())
@app.post('/staff/logout')
@staff
def logout():
 check_csrf();session.clear();return 'Signed out'
@app.get('/staff/requests')
@staff
def requests_list():
 init_db()
 with db() as c:
  rows=c.execute('SELECT id,category,payload,state,created_at FROM cap_requests ORDER BY id DESC LIMIT 100').fetchall()
 return render_template_string('<h1>Requests</h1><a href="/staff">Back</a>{% for row in rows %}<article><h2>{{row[1]}} #{{row[0]}}</h2><p>{{row[3]}} · {{row[4]}}</p>{% for k,v in row[2].items() %}<p>{{k}}: {{v}}</p>{% endfor %}<form method="post" action="/staff/requests/{{row[0]}}"><input type="hidden" name="csrf" value="{{csrf}}"><select name="state"><option>new</option><option>reviewing</option><option>closed</option></select><button>Update</button></form></article>{% endfor %}',rows=rows,csrf=token())
@app.post('/staff/requests/<int:rid>')
@staff
def request_update(rid):
 check_csrf();state=request.form.get('state')
 if state not in ('new','reviewing','closed'): abort(400)
 with db() as c: c.execute('UPDATE cap_requests SET state=%s WHERE id=%s',(state,rid))
 return '<a href="/staff/requests">Return to requests</a>'
@app.route('/staff/content',methods=['GET','POST'])
@staff
def content_edit():
 init_db()
 if request.method=='POST':
  check_csrf();module=request.form.get('module','');title=request.form.get('title','').strip();body=request.form.get('body','').strip()
  if module not in MODULES or not title or len(title)>200 or len(body)>10000: abort(400)
  with db() as c: c.execute('INSERT INTO cap_content(module,title,body,published) VALUES (%s,%s,%s,%s)',(module,title,body,request.form.get('published')=='yes'))
 with db() as c: rows=c.execute('SELECT id,module,title,published FROM cap_content ORDER BY id DESC LIMIT 100').fetchall()
 return render_template_string('<h1>Manage content</h1><a href="/staff">Back</a><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><label>Section <select name="module">{% for m in modules %}<option>{{m}}</option>{% endfor %}</select></label><label>Title <input name="title" maxlength="200" required></label><label>Content <textarea name="body" maxlength="10000"></textarea></label><label><input type="checkbox" name="published" value="yes">Publish</label><button>Save</button></form>{% for row in rows %}<p>{{row}}</p>{% endfor %}',modules=MODULES,rows=rows,csrf=token())
@app.get('/api/content/<module>')
def published_content(module):
 if module not in MODULES: abort(404)
 if not configured(): return jsonify(items=[])
 init_db()
 with db() as c: rows=c.execute('SELECT id,title,body FROM cap_content WHERE module=%s AND published=true ORDER BY id DESC LIMIT 100',(module,)).fetchall()
 return jsonify(items=[dict(id=r[0],title=r[1],body=r[2]) for r in rows])
