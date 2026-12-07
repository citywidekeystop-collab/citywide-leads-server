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
