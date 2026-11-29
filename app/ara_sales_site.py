"""Public ARA sales site. Restricted server-side prospect intake; no privileged database key."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from html import escape
import os
import json
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

INTAKE_LIMIT = threading.BoundedSemaphore(4)
PUBLIC_ORIGIN = "https://jhiii-ara-sales.onrender.com"
API_URL = "https://jhlhetediikvheqnhyoj.supabase.co/rest/v1/rpc/ara_capture_prospect"

PILOT = "https://jhiii-ara-institutional-pilot.onrender.com"
CONTACT = "james@jhiii.com"
INDUSTRIES = {
 "banking": ("Banking", "Organize regulatory change, evidence and control ownership.", "Community banks, credit unions and financial institutions", ["Regulatory change screening", "Obligation assignment", "Evidence review and audit preparation"], "Core workflows tested with fictional banking records; regulatory coverage remains incomplete."),
 "manufacturing": ("Manufacturing", "Make safety and environmental compliance easier to manage.", "Manufacturers and industrial operators", ["Safety and environmental obligations", "Inspection preparation", "Responsible owners and deadlines"], "Reference catalog established; industry-specific regulatory monitoring and acceptance testing remain pending."),
 "mining": ("Mining", "Bring accountability to mine safety and environmental obligations.", "Mining operators and contractors", ["Safety documentation", "Environmental obligations", "Inspection and evidence records"], "Reference catalog established; industry-specific validation remains pending."),
 "insurance": ("Insurance", "Coordinate regulatory obligations across operating jurisdictions.", "Insurers and administrators", ["State regulatory scope", "Compliance ownership", "Evidence and review history"], "Reference catalog established; state-specific coverage remains under development."),
 "healthcare": ("Healthcare", "Manage compliance workflows without exposing patient information.", "Independent healthcare organizations and provider groups", ["Policy and training evidence", "Regulatory change assessment", "Control ownership and audit preparation"], "Reference catalog established; healthcare-specific validation remains pending. No patient data permitted."),
 "energy": ("Energy", "Coordinate regulatory, safety and environmental responsibilities.", "Energy operators, distributors and utilities", ["Regulatory responsibility tracking", "Safety and environmental evidence", "Audit preparation"], "Reference catalog established; industry-specific validation remains pending.")
}

STYLE = """
:root{color-scheme:light;--navy:#10243d;--ink:#152b42;--muted:#52667b;--accent:#087f79;--line:#dce5ed;--bg:#f4f7fa}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:white;color:var(--ink);font:16px/1.55 system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}a{color:var(--accent)}header{background:var(--navy);color:white}nav{max-width:1120px;margin:auto;padding:19px 24px;display:flex;align-items:center;justify-content:space-between;gap:18px;flex-wrap:wrap}nav a{color:white;text-decoration:none}.brand{font-size:16px;font-weight:800;letter-spacing:.06em}.brand small{display:block;font-size:11px;letter-spacing:.16em;color:#96d8cf}.navlinks{display:flex;gap:18px;flex-wrap:wrap;font-size:14px}.hero{background:var(--navy);color:#fff;padding:68px 24px 76px}.wrap{max-width:1072px;margin:auto}.eyebrow{font-size:12px;font-weight:750;letter-spacing:.15em;text-transform:uppercase;color:#97dbd4}.hero h1{font-size:clamp(2rem,5.5vw,3.8rem);line-height:1.08;letter-spacing:-.035em;max-width:850px;margin:16px 0}.hero p{max-width:690px;color:#dce6ef;font-size:19px}.hero p.note{font-size:13px;color:#b9cbd9}.actions{display:flex;gap:12px;flex-wrap:wrap;margin-top:27px}.button{display:inline-block;background:var(--accent);color:white;border:0;border-radius:8px;font:inherit;font-weight:700;padding:12px 20px;text-decoration:none;cursor:pointer}.hero .button{background:#9de1d3;color:#10243d}.hero .secondary{background:transparent;color:white;border:1px solid #a3b7ca}section{padding:56px 24px;border-bottom:1px solid var(--line)}section h2{font-size:clamp(1.5rem,3.6vw,2.1rem);letter-spacing:-.025em;margin:0 0 12px}.lead{max-width:800px;color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:16px;margin-top:24px}.card{border:1px solid var(--line);border-radius:12px;padding:22px;background:white}.card h3{margin:0 0 8px;font-size:18px}.card p{color:var(--muted);font-size:14px}.card a{font-weight:700;text-decoration:underline;text-underline-offset:3px}.soft{background:var(--bg)}.formgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(225px,1fr));gap:16px;margin:24px 0}.field{display:flex;flex-direction:column;gap:5px}.field label{font-weight:650;font-size:14px}input,select,textarea{border:1px solid #b7c7d6;border-radius:7px;padding:10px;background:white;color:var(--ink);font:inherit;width:100%;min-height:44px}textarea{resize:vertical}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px;margin-top:22px}.metric{padding:16px;border:1px solid var(--line);border-radius:10px;background:#fff}.metric small{display:block;color:var(--muted)}.metric strong{display:block;font-size:clamp(1.25rem,3vw,1.7rem);font-variant-numeric:tabular-nums}.note{font-size:13px;color:var(--muted);max-width:850px}.status{border-left:4px solid #087f79;padding:12px 16px;background:#edf8f6;margin:20px 0}.check{display:flex;align-items:flex-start;gap:10px;max-width:800px;margin:14px 0}.check input{width:19px;min-height:19px;margin-top:4px}footer{background:var(--navy);color:#cbd9e5;padding:28px 24px;font-size:13px}footer a{color:white}.full{grid-column:1/-1}h3{line-height:1.3}ul{padding-left:22px}a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid #f0aa3c;outline-offset:3px}@media(max-width:560px){nav{padding:14px 18px}.hero{padding:42px 18px}section{padding:38px 18px}.navlinks{gap:12px}.hero p{font-size:16px}}
"""
SCRIPT = r"""
(function(){
 const money = n => new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:0}).format(n);
 const calc = document.getElementById('calculator');
 function calculate(){
   if (!calc.reportValidity()) return;
   const f = new FormData(calc), n = x => Number(f.get(x));
   const hours = n('staff')*n('hours')*n('weeks')*n('reduction')/100;
   const net = n('cash')-n('additional')-n('subscription')-n('implementation');
   const fee = Math.max(net,0)*n('rate')/100;
   document.getElementById('recovered').textContent=hours.toLocaleString('en-US',{maximumFractionDigits:0});
   document.getElementById('capacity').textContent=money(hours*n('hourly'));
   document.getElementById('net').textContent=money(net-fee);
   document.getElementById('fee').textContent=money(fee);
 }
 if(calc){calc.addEventListener('submit',e=>{e.preventDefault();calculate();});calculate();}
 const form=document.getElementById('trial-form');
 if(form){form.addEventListener('submit',async e=>{
   e.preventDefault();
   if(!form.reportValidity())return;
   const f=new FormData(form);
   const lines=['ARA controlled evaluation inquiry', '', 'Name: '+f.get('name'), 'Work email: '+f.get('email'), 'Organization: '+f.get('company'), 'Role: '+f.get('role'), 'Industry: '+f.get('industry'), 'Operating jurisdictions: '+f.get('jurisdiction'), 'Request: '+f.get('request'), 'Primary goal: '+f.get('goal'), '', 'I understand this is a controlled evaluation using fictional or non-sensitive information, subject to qualification, scope and availability.'];
   const draft=lines.join('\n');
   document.getElementById('draft').value=draft;
   document.getElementById('draft-panel').hidden=false;
   document.getElementById('email-link').href='mailto:'+form.dataset.contact+'?subject='+encodeURIComponent('ARA evaluation inquiry')+'&body='+encodeURIComponent(draft);
   const status=document.getElementById('submission-status');
   const submit=document.getElementById('send-application');
   if(e.submitter && e.submitter.id==='prepare-email'){
     status.textContent='Email draft prepared — not submitted.';
     document.getElementById('draft-panel').scrollIntoView({behavior:'smooth'});
     return;
   }
   if(submit.disabled)return;
   submit.disabled=true;
   status.textContent='Submitting application…';
   try{
     const payload=Object.fromEntries(f.entries());
     payload.consent=form.elements.consent.checked;
     const response=await fetch('/api/application',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
     const result=await response.json();
     if(!response.ok || result.accepted!==true)throw new Error('not confirmed');
     status.textContent='Application received for review. If you submitted recently, your previous application remains on file. No account or trial has been activated.';
     document.getElementById('draft-panel').hidden=true;
     form.reset();
   }catch(err){
     status.textContent='Online submission could not be confirmed. You can retry or use the email draft below.';
     document.getElementById('draft-panel').hidden=false;
   }finally{submit.disabled=false;}
   status.scrollIntoView({behavior:'smooth'});
 });}
})();
"""
def field(label,name,value,minimum,maximum,step="1"):
    return f'<div class="field"><label for="{name}">{label}</label><input id="{name}" name="{name}" type="number" required min="{minimum}" max="{maximum}" step="{step}" value="{value}"></div>'

def render_page(slug=None):
    entry = INDUSTRIES.get(slug)
    title = entry[0] + " compliance | ARA" if entry else "ARA | JH III Compliance"
    headline = entry[1] if entry else "Regulatory intelligence. Clear accountability. Measurable value."
    intro = (entry[2] + " — explore a controlled evaluation of ARA's common compliance workflows.") if entry else "ARA brings regulatory screening, obligation ownership, evidence and risk reporting into one controlled workspace. Evaluate the platform across six regulated industries."
    industry_options = ''.join(f'<option value="{escape(v[0])}" {"selected" if k==slug else ""}>{escape(v[0])}</option>' for k,v in INDUSTRIES.items())
    cards = ''.join(f'<article class="card"><h3>{escape(v[0])}</h3><p>{escape(v[1])}</p><a href="/industries/{k}">Explore {escape(v[0])}</a></article>' for k,v in INDUSTRIES.items())
    focus = ''
    if entry:
        items=''.join('<li>'+escape(x)+'</li>' for x in entry[3])
        focus=f'<section><div class="wrap"><h2>{escape(entry[0])} evaluation scope</h2><ul>{items}</ul><div class="status">{escape(entry[4])}</div><p class="note">These are proposed workflows, not a certification or comprehensive statement of applicable law. Scope must be reviewed with your compliance team.</p></div></section>'
    fields=''.join([
        field("Relevant employees","staff",8,0,100000),field("Hours per employee per week","hours",10,0,80,"0.5"),
        field("Hourly loaded labor cost (USD)","hourly",75,0,10000,"0.01"),field("Working weeks per year","weeks",48,1,52),
        field("Estimated time reduction (%)","reduction",40,0,100),field("Separately estimated cash savings (USD)","cash",0,0,100000000000,"0.01"),
        field("Additional costs (USD)","additional",0,0,100000000000,"0.01"),field("Illustrative annual subscription (USD)","subscription",36000,0,100000000000,"0.01"),
        field("Illustrative implementation fee (USD)","implementation",10000,0,100000000000,"0.01"),field("Proposed performance fee (%)","rate",15,0,100,"0.01")
    ])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title><meta name="description" content="Explore a controlled ARA compliance automation evaluation across six industries."><link rel="stylesheet" href="/assets/style.css"><script src="/assets/site.js" defer></script></head>
<body><header><nav><a href="/" class="brand">JH III COMPLIANCE<small>ARA · ASSURANCE / RISK / AUTOMATION</small></a><div class="navlinks"><a href="/#industries">Industries</a><a href="/#savings">Savings</a><a href="/#trial">Request evaluation</a><a href="{PILOT}">Institution login</a></div></nav></header>
<main><div class="hero"><div class="wrap"><div class="eyebrow">Controlled institutional evaluation</div><h1>{escape(headline)}</h1><p>{escape(intro)}</p><div class="actions"><a class="button" href="#trial">Request a 30-day free evaluation</a><a class="button secondary" href="#savings">Estimate savings</a></div><p class="note">By application only. No automatic charges. Fictional or non-sensitive test information only.</p></div></div>
{focus}
<section id="industries"><div class="wrap"><h2>Six industries. One compliance engine.</h2><p class="lead">Designed to support industry-specific regulatory scopes through common workflows. Banking is the initial tested pilot; other modules require further validation.</p><div class="grid">{cards}</div></div></section>
<section class="soft"><div class="wrap"><h2>What the evaluation demonstrates</h2><div class="grid"><article class="card"><h3>Regulatory screening</h3><p>Review potential regulatory matches and evaluate relevance with human oversight.</p></article><article class="card"><h3>Evidence and ownership</h3><p>Assign responsibilities and examine evidence, reviews and audit history.</p></article><article class="card"><h3>Value measurement</h3><p>Estimate recovered time separately from potential cash reductions.</p></article></div></div></section>
<section id="savings"><div class="wrap"><h2>ARA savings calculator</h2><p class="lead">Build an illustrative business case using your own assumptions. The calculation runs in your browser and is not stored or submitted.</p><form id="calculator"><div class="formgrid">{fields}</div><button type="submit" class="button">Calculate estimate</button></form><div class="metrics" aria-live="polite"><div class="metric"><small>Estimated hours recovered</small><strong id="recovered">—</strong></div><div class="metric"><small>Productivity capacity (not cash)</small><strong id="capacity">—</strong></div><div class="metric"><small>Illustrative performance fee</small><strong id="fee">—</strong></div><div class="metric"><small>Net estimated customer cash benefit after fees</small><strong id="net">—</strong></div></div><p class="note">Productivity capacity is not added to cash savings. Performance fee = positive net cash savings before performance fee × proposed rate. Pricing assumptions are illustrative and subject to agreement. Actual cash savings must be independently supported.</p></div></section>
<section id="trial" class="soft"><div class="wrap"><h2>Request a complimentary 30-day evaluation</h2><p class="lead">Tell us about your organization. We will review the proposed scope and arrange a remote introduction before any authorized trial is activated. No automatic enrollment or renewal.</p><form id="trial-form" data-contact="{CONTACT}"><div class="formgrid">
<div class="field"><label for="name">Your name</label><input id="name" name="name" required maxlength="100" autocomplete="name"></div>
<div class="field"><label for="email">Work email</label><input id="email" name="email" type="email" required maxlength="150" autocomplete="email"></div>
<div class="field"><label for="company">Organization</label><input id="company" name="company" required maxlength="150" autocomplete="organization"></div>
<div class="field"><label for="role">Position</label><input id="role" name="role" required maxlength="100" autocomplete="organization-title"></div>
<div class="field"><label for="industry">Industry</label><select name="industry" id="industry" required>{industry_options}</select></div>
<div class="field"><label for="jurisdiction">Operating country / states</label><input id="jurisdiction" name="jurisdiction" required maxlength="150"></div>
<div class="field full"><label for="request">Request type</label><select name="request" id="request"><option>30-day controlled evaluation</option><option>Remote product demonstration</option><option>Savings assessment</option></select></div>
<div class="field full"><label for="goal">Main compliance challenge (no confidential information)</label><textarea name="goal" id="goal" required maxlength="500" rows="3"></textarea></div></div>
<label class="check"><input type="checkbox" name="consent" required><span>I understand this is a limited evaluation subject to qualification, not legal advice or a production compliance service. I will not include confidential, personal customer or patient information. I agree that JH III Compliance may store these business contact and inquiry details to review my request and contact me about it.</span></label><p class="note">To request correction or removal of your application, contact <a href="mailto:{CONTACT}">{CONTACT}</a>. Your application is not a contract or an automatic subscription.</p>
<div class="actions"><button class="button" id="send-application" type="submit">Submit evaluation application</button><button class="button" id="prepare-email" type="submit">Prepare email instead</button></div></form><p id="submission-status" role="status" aria-live="polite"></p><div id="draft-panel" hidden class="card" aria-live="polite"><h3>Application prepared — not sent</h3><p>Review the draft and open your email app to send it to JH III Compliance. If your email app does not open, copy the draft and send it manually.</p><label for="draft">Application draft</label><textarea id="draft" rows="12" readonly></textarea><div class="actions"><a class="button" id="email-link" href="mailto:{CONTACT}">Open email app</a></div><p class="note">Recipient: {CONTACT}. The email option sends your details only when you send the draft. Direct online submissions are stored for evaluation follow-up.</p></div><noscript><p>JavaScript is needed for the calculator and application builder. Contact <a href="mailto:{CONTACT}">{CONTACT}</a> to request an evaluation.</p></noscript><p class="note">Current onboarding scope: United States. Other jurisdictions are considered for future development. No confidential data is needed for an initial discussion.</p></div></section>
</main><footer><div class="wrap">JH III Compliance · ARA — Assurance, Risk &amp; Automation<br>Controlled evaluation only. Not legal advice, regulatory certification, or unrestricted production access. <a href="{PILOT}">Authorized institutional login</a>.</div></footer></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path=urlsplit(self.path).path.rstrip("/") or "/"
        if path=="/health": return self.respond(200,"text/plain; charset=utf-8","ok")
        if path=="/assets/style.css": return self.respond(200,"text/css; charset=utf-8",STYLE)
        if path=="/assets/site.js": return self.respond(200,"application/javascript; charset=utf-8",SCRIPT)
        if path=="/": return self.respond(200,"text/html; charset=utf-8",render_page())
        if path.startswith("/industries/") and path.count("/")==2:
            slug=path.split("/")[-1]
            if slug in INDUSTRIES: return self.respond(200,"text/html; charset=utf-8",render_page(slug))
        return self.respond(404,"text/plain; charset=utf-8","Page not found")
    def do_POST(self):
        self.close_connection=True
        def reply(code,accepted=False):
            return self.respond(code,"application/json; charset=utf-8",json.dumps({"accepted":accepted}))
        if urlsplit(self.path).path!="/api/application":
            return reply(404)
        if self.headers.get("Origin")!=PUBLIC_ORIGIN or self.headers.get("Content-Type","").split(";")[0].strip().lower()!="application/json":
            return reply(403)
        if self.headers.get("Transfer-Encoding"):
            return reply(400)
        try:
            length=int(self.headers.get("Content-Length","0"))
        except ValueError:
            return reply(400)
        if not 0<length<=8192:
            return reply(413)
        if not INTAKE_LIMIT.acquire(blocking=False):
            return reply(503)
        try:
            self.connection.settimeout(10)
            payload=json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload,dict) or payload.get("consent") is not True:
                return reply(400)
            mapping={"name":("p_name",2,100),"email":("p_email",5,150),"company":("p_org",2,150),"role":("p_position",2,100),"industry":("p_industry",2,30),"jurisdiction":("p_jurisdiction",2,150),"request":("p_request",2,50),"goal":("p_goal",5,500)}
            args={"p_consent":True}
            for field,(param,low,high) in mapping.items():
                value=payload.get(field)
                if not isinstance(value,str) or not low<=len(value.strip())<=high:
                    return reply(400)
                args[param]=value.strip()
            token=os.getenv("ARA_INTAKE_TOKEN","")
            key=os.getenv("SUPABASE_PUBLISHABLE_KEY","")
            if len(token)!=72 or not key.startswith("sb_publishable_"):
                return reply(503)
            args["p_token"]=token
            request=Request(API_URL,data=json.dumps(args).encode("utf-8"),headers={"apikey":key,"Content-Type":"application/json","Accept":"application/json"},method="POST")
            with urlopen(request,timeout=12) as response:
                if response.status!=200 or json.loads(response.read(1024)) is not True:
                    return reply(502)
            return reply(200,True)
        except (ValueError,UnicodeError,TimeoutError):
            return reply(400)
        except HTTPError as error:
            return reply(400 if error.code==400 else 503)
        except (URLError,OSError):
            return reply(503)
        finally:
            INTAKE_LIMIT.release()

    def respond(self,status,ctype,body):
        data=body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Frame-Options","DENY")
        self.end_headers()
        self.wfile.write(data)
    def log_message(self,fmt,*args):
        # Avoid query-string logging.
        pass

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0",int(os.getenv("PORT","10000"))),Handler).serve_forever()
