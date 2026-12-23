"""OpsMind AI — local enterprise workflow automation prototype."""
import csv, io, json, os, secrets, sqlite3, hashlib, hmac, threading, time
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
DB = Path(os.getenv("OPSMIND_DB", ROOT / "data" / "opsmind.db"))
SECURE_COOKIE = os.getenv("OPSMIND_SECURE_COOKIE", "0") == "1"

def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def future(minutes):
    return (datetime.now(timezone.utc)+timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")

def pw_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 250000).hex()

def verify(password, encoded):
    return hmac.compare_digest(pw_hash(password, encoded.split(":")[0]), encoded)

@contextmanager
def db(write=False):
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        if write: con.execute("BEGIN IMMEDIATE")
        yield con
        if write: con.commit()
    except Exception:
        con.rollback()
        raise
    finally: con.close()

def rows(c, sql, params=()):
    return [dict(r) for r in c.execute(sql, params).fetchall()]

def one(c, sql, params=()):
    r = c.execute(sql, params).fetchone()
    return dict(r) if r else None

def audit(c, actor, action, detail):
    c.execute("INSERT INTO audit(actor,action,detail,created_at) VALUES(?,?,?,?)",(actor,action,detail,now()))

def notify(c, user, message):
    c.execute("INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)",(user,message,now()))

def init():
    with db(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','manager','employee')));
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id),csrf TEXT NOT NULL,expires TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY,title TEXT NOT NULL,description TEXT NOT NULL,assignee INTEGER REFERENCES users(id),priority TEXT NOT NULL,status TEXT NOT NULL, due_date TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS workflows(id INTEGER PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL,steps TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1, interval_minutes INTEGER NOT NULL DEFAULT 0,next_run TEXT,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,workflow_id INTEGER REFERENCES workflows(id),workflow_name TEXT NOT NULL,steps TEXT NOT NULL,status TEXT NOT NULL,step_index INTEGER NOT NULL DEFAULT 0,started_at TEXT NOT NULL,finished_at TEXT,triggered_by TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY,run_id INTEGER REFERENCES runs(id),title TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',requested_at TEXT NOT NULL,decided_by TEXT,decided_at TEXT);
        CREATE TABLE IF NOT EXISTS run_events(id INTEGER PRIMARY KEY,run_id INTEGER REFERENCES runs(id),message TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),message TEXT NOT NULL,created_at TEXT NOT NULL,is_read INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,actor TEXT NOT NULL,action TEXT NOT NULL,detail TEXT NOT NULL,created_at TEXT NOT NULL);
        """)
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]: return
        for name,email,password,role in [
            ("Arpan Gayen","admin@opsmind.local","Admin@12345","admin"),
            ("Maya Sen","manager@opsmind.local","Manager@12345","manager"),
            ("Rohan Das","employee@opsmind.local","Employee@12345","employee"),
            ("Ananya Roy","ananya@opsmind.local","Employee@12345","employee")]:
            c.execute("INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)",(name,email,pw_hash(password),role))
        for i,(title,desc,assignee,priority,status) in enumerate([
            ("Review Q4 operational report","Validate departmental metrics and submit feedback.",2,"High","In progress"),
            ("Prepare onboarding documents","Collect policy forms and employee details.",3,"Medium","To do"),
            ("Reconcile vendor invoices","Match purchase orders against invoices.",4,"High","Review"),
            ("Update internal knowledge base","Publish revised process guidance.",3,"Low","Done"),
            ("Audit access permissions","Check access requests for the operations team.",2,"High","To do"),
            ("Publish weekly performance summary","Share the weekly operations report.",4,"Medium","Done"),
            ("Check supplier compliance","Review the supplier checklist.",3,"Medium","In progress"),
            ("Verify project handover","Confirm deliverables are complete.",2,"Low","Done")]):
            due=(datetime.now(timezone.utc)+timedelta(days=i-2)).date().isoformat()
            c.execute("INSERT INTO tasks(title,description,assignee,priority,status,due_date,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",(title,desc,assignee,priority,status,due,now(),now()))
        workflows=[
            ("Employee onboarding","Coordinate onboarding tasks and manager authorization.",[
                {"type":"task","title":"Prepare new employee onboarding checklist","assignee":3,"priority":"High"},
                {"type":"approval","title":"Approve onboarding documents"},
                {"type":"notification","title":"Onboarding approved. Begin welcome orientation.","assignee":3}]),
            ("Weekly operations review","Assign a report and notify the operations manager.",[
                {"type":"task","title":"Compile weekly operations report","assignee":4,"priority":"Medium"},
                {"type":"notification","title":"Weekly report task assigned.","assignee":2}]),
            ("Vendor payment review","Request approval before notifying finance.",[
                {"type":"approval","title":"Approve vendor payment request"},
                {"type":"notification","title":"Vendor review approved.","assignee":2}])]
        for name,desc,steps in workflows: c.execute("INSERT INTO workflows(name,description,steps,created_at) VALUES(?,?,?,?)",(name,desc,json.dumps(steps),now()))
        audit(c,"System","Workspace initialized","Demo workspace and sample records created")
        notify(c,1,"Your OpsMind workspace is ready.")
        notify(c,2,"Review pending tasks in the operations queue.")

def run_event(c,rid,msg):
    c.execute("INSERT INTO run_events(run_id,message,created_at) VALUES(?,?,?)",(rid,msg,now()))

def advance(c,rid):
    r=one(c,"SELECT * FROM runs WHERE id=?",(rid,))
    steps=json.loads(r["steps"])
    index=r["step_index"]
    while index<len(steps):
        s=steps[index]
        if s["type"]=="task":
            c.execute("INSERT INTO tasks(title,description,assignee,priority,status,due_date,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",(s["title"],"Generated by "+r["workflow_name"],s["assignee"],s["priority"],"To do",(datetime.now(timezone.utc)+timedelta(days=3)).date().isoformat(),now(),now()))
            notify(c,s["assignee"],"New task: "+s["title"])
            run_event(c,rid,"Created task: "+s["title"])
        elif s["type"]=="notification":
            notify(c,s["assignee"],s["title"])
            run_event(c,rid,"Delivered internal notification")
        elif s["type"]=="approval":
            c.execute("INSERT INTO approvals(run_id,title,requested_at) VALUES(?,?,?)",(rid,s["title"],now()))
            c.execute("UPDATE runs SET status='Waiting approval',step_index=? WHERE id=?",(index+1,rid))
            for u in rows(c,"SELECT id FROM users WHERE role IN ('admin','manager')"):
                notify(c,u["id"],"Approval required: "+s["title"])
            run_event(c,rid,"Waiting for approval: "+s["title"])
            return
        index+=1
        c.execute("UPDATE runs SET step_index=? WHERE id=?",(index,rid))
    c.execute("UPDATE runs SET status='Completed',finished_at=? WHERE id=?",(now(),rid))
    run_event(c,rid,"Workflow completed")

def start_run(c,w,actor):
    if not w["enabled"]: raise HTTPException(409,"Workflow is disabled")
    rid=c.execute("INSERT INTO runs(workflow_id,workflow_name,steps,status,started_at,triggered_by) VALUES(?,?,?,?,?,?)",(w["id"],w["name"],w["steps"],"Running",now(),actor)).lastrowid
    run_event(c,rid,"Workflow started by "+actor)
    advance(c,rid)
    audit(c,actor,"Workflow executed",w["name"]+" · Run #"+str(rid))
    return rid

def scheduler(stop):
    while not stop.wait(5):
        try:
            with db(True) as c:
                for w in rows(c,"SELECT * FROM workflows WHERE enabled=1 AND interval_minutes>0 AND next_run<=?",(now(),)):
                    # Serialize scheduling with all other writes; skip overlapping pending runs.
                    if not one(c,"SELECT id FROM runs WHERE workflow_id=? AND status IN ('Running','Waiting approval')",(w["id"],)):
                        start_run(c,w,"Scheduler")
                    c.execute("UPDATE workflows SET next_run=? WHERE id=?",(future(w["interval_minutes"]),w["id"]))
        except Exception as exc:
            print("Scheduler error:",exc,flush=True)

@asynccontextmanager
async def lifespan(app):
    init()
    stop=threading.Event()
    t=threading.Thread(target=scheduler,args=(stop,),daemon=True)
    t.start()
    yield
    stop.set()
    t.join(timeout=6)

app=FastAPI(title="OpsMind AI API",version="1.0",lifespan=lifespan)
app.mount("/static",StaticFiles(directory=ROOT/"static"),name="static")

def token_hash(token): return hashlib.sha256(token.encode()).hexdigest()

def user(request, c, roles=None, write=False):
    token=request.cookies.get("opsmind_session","")
    u=one(c,"SELECT u.id,u.name,u.email,u.role,s.csrf FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?",(token_hash(token),now()))
    if not u: raise HTTPException(401,"Please sign in")
    if roles and u["role"] not in roles: raise HTTPException(403,"Permission denied")
    if write and not hmac.compare_digest(request.headers.get("X-CSRF-Token",""),u["csrf"]): raise HTTPException(403,"Invalid request token")
    return u

LEADS=("admin","manager")
STATUSES=("To do","In progress","Review","Done")
PRIORITIES=("Low","Medium","High")
def required(s,field,maxlen=200):
    if not isinstance(s,str) or not s.strip() or len(s.strip())>maxlen: raise HTTPException(422,f"Invalid {field}")
    return s.strip()
def exists(c, table, id):
    if not isinstance(id,int) or not one(c,f"SELECT id FROM {table} WHERE id=?",(id,)): raise HTTPException(422,"Invalid record reference")
def item(c,table,id):
    r=one(c,f"SELECT * FROM {table} WHERE id=?",(id,))
    if not r: raise HTTPException(404,"Record not found")
    return r

@app.get("/")
def index(): return FileResponse(ROOT/"static"/"index.html")

class Login(BaseModel):
    email:str=Field(max_length=254)
    password:str=Field(max_length=128)

@app.post("/api/login")
def login(body:Login):
    with db(True) as c:
        u=one(c,"SELECT * FROM users WHERE email=?",(body.email.strip().lower(),))
        if not u or not verify(body.password,u["password"]): raise HTTPException(401,"Invalid email or password")
        token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(24)
        c.execute("DELETE FROM sessions WHERE expires<=?",(now(),))
        c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(token_hash(token),u["id"],csrf,future(720)))
        audit(c,u["name"],"Signed in","Workspace access")
        response=JSONResponse({k:u[k] for k in ("id","name","email","role")} | {"csrf":csrf})
        response.set_cookie("opsmind_session",token,httponly=True,samesite="strict",secure=SECURE_COOKIE,max_age=43200)
        return response

@app.post("/api/logout")
def logout(request:Request):
    with db(True) as c:
        u=user(request,c,write=True)
        c.execute("DELETE FROM sessions WHERE token=?",(token_hash(request.cookies["opsmind_session"]),))
        audit(c,u["name"],"Signed out","Workspace access")
    r=JSONResponse({"ok":True}); r.delete_cookie("opsmind_session"); return r

@app.get("/api/me")
def me(request:Request):
    with db() as c: return user(request,c)

@app.get("/api/workspace")
def workspace(request:Request):
    with db() as c:
        u=user(request,c)
        lead=u["role"] in LEADS
        tasks=rows(c,"SELECT t.*,u.name AS assignee_name FROM tasks t JOIN users u ON u.id=t.assignee"+("" if lead else " WHERE t.assignee=?")+" ORDER BY t.id DESC",() if lead else (u["id"],))
        return {"tasks":tasks,"users":rows(c,"SELECT id,name,email,role FROM users ORDER BY id") if lead else [{"id":u["id"],"name":u["name"],"role":u["role"]}],
                "workflows":[w|{"steps":json.loads(w["steps"])} for w in rows(c,"SELECT * FROM workflows ORDER BY id DESC")] if lead else [],
                "runs":[{k:v for k,v in r.items() if k!="steps"} for r in rows(c,"SELECT * FROM runs ORDER BY id DESC LIMIT 100")] if lead else [],
                "approvals":rows(c,"SELECT a.*,r.workflow_name FROM approvals a JOIN runs r ON r.id=a.run_id ORDER BY a.id DESC") if lead else [],
                "notifications":rows(c,"SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC",(u["id"],)),
                "audit":rows(c,"SELECT * FROM audit ORDER BY id DESC LIMIT 100") if u["role"]=="admin" else []}

@app.post("/api/tasks")
def create_task(request:Request, p:dict):
    with db(True) as c:
        u=user(request,c,LEADS,True)
        title=required(p.get("title"),"title"); assignee=p.get("assignee"); exists(c,"users",assignee)
        priority=p.get("priority","Medium")
        if priority not in PRIORITIES: raise HTTPException(422,"Invalid priority")
        due=p.get("due_date") or None
        if due:
            try: datetime.strptime(due,"%Y-%m-%d")
            except (ValueError,TypeError): raise HTTPException(422,"Invalid due date")
        desc=str(p.get("description",""))[:2000]
        id=c.execute("INSERT INTO tasks(title,description,assignee,priority,status,due_date,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",(title,desc,assignee,priority,"To do",due,now(),now())).lastrowid
        notify(c,assignee,"New task: "+title); audit(c,u["name"],"Task created",title)
        return {"id":id}

@app.patch("/api/tasks/{id}")
def update_task(id:int,request:Request,p:dict):
    with db(True) as c:
        u=user(request,c,write=True); t=item(c,"tasks",id)
        if u["role"] not in LEADS and t["assignee"]!=u["id"]: raise HTTPException(403,"Permission denied")
        status=p.get("status")
        if status not in STATUSES: raise HTTPException(422,"Invalid status")
        c.execute("UPDATE tasks SET status=?,updated_at=? WHERE id=?",(status,now(),id))
        audit(c,u["name"],"Task status updated",t["title"]+" → "+status); return {"ok":True}

@app.delete("/api/tasks/{id}")
def delete_task(id:int,request:Request):
    with db(True) as c:
        u=user(request,c,LEADS,True); t=item(c,"tasks",id)
        c.execute("DELETE FROM tasks WHERE id=?",(id,)); audit(c,u["name"],"Task deleted",t["title"]); return {"ok":True}

def workflow_data(c,p):
    name=required(p.get("name"),"name"); desc=str(p.get("description",""))[:2000]; steps=p.get("steps")
    if not isinstance(steps,list) or not 1<=len(steps)<=20: raise HTTPException(422,"Add 1–20 steps")
    cleaned=[]
    for s in steps:
        if not isinstance(s,dict) or s.get("type") not in ("task","approval","notification"): raise HTTPException(422,"Invalid step type")
        step={"type":s["type"],"title":required(s.get("title"),"step title",500)}
        if s["type"]!="approval":
            exists(c,"users",s.get("assignee")); step["assignee"]=s["assignee"]
        if s["type"]=="task":
            if s.get("priority") not in PRIORITIES: raise HTTPException(422,"Invalid priority")
            step["priority"]=s["priority"]
        cleaned.append(step)
    interval=p.get("interval_minutes",0)
    if type(interval)!=int or interval not in (0,1,5,15,60,1440,10080): raise HTTPException(422,"Invalid schedule")
    return name,desc,json.dumps(cleaned),interval,future(interval) if interval else None

@app.post("/api/workflows")
def create_workflow(request:Request,p:dict):
    with db(True) as c:
        u=user(request,c,LEADS,True); data=workflow_data(c,p)
        id=c.execute("INSERT INTO workflows(name,description,steps,interval_minutes,next_run,created_at) VALUES(?,?,?,?,?,?)",(*data,now())).lastrowid
        audit(c,u["name"],"Workflow created",data[0]); return {"id":id}

@app.put("/api/workflows/{id}")
def edit_workflow(id:int,request:Request,p:dict):
    with db(True) as c:
        u=user(request,c,LEADS,True); item(c,"workflows",id); data=workflow_data(c,p)
        c.execute("UPDATE workflows SET name=?,description=?,steps=?,interval_minutes=?,next_run=? WHERE id=?",(*data,id))
        audit(c,u["name"],"Workflow updated",data[0]); return {"ok":True}

@app.patch("/api/workflows/{id}")
def toggle_workflow(id:int,request:Request,p:dict):
    with db(True) as c:
        u=user(request,c,LEADS,True); w=item(c,"workflows",id)
        if type(p.get("enabled"))!=bool: raise HTTPException(422,"Invalid enabled value")
        c.execute("UPDATE workflows SET enabled=?,next_run=? WHERE id=?",(int(p["enabled"]),future(w["interval_minutes"]) if w["interval_minutes"] else None,id))
        audit(c,u["name"],"Workflow "+("enabled" if p["enabled"] else "disabled"),w["name"]); return {"ok":True}

@app.post("/api/workflows/{id}/run")
def execute_workflow(id:int,request:Request):
    with db(True) as c:
        u=user(request,c,LEADS,True); w=item(c,"workflows",id)
        return {"run_id":start_run(c,w,u["name"])}

@app.get("/api/runs/{id}")
def get_run(id:int,request:Request):
    with db() as c:
        user(request,c,LEADS); r=item(c,"runs",id)
        r["steps"]=json.loads(r["steps"])
        return {"run":r,"events":rows(c,"SELECT * FROM run_events WHERE run_id=? ORDER BY id",(id,))}

@app.post("/api/approvals/{id}")
def decide(id:int,request:Request,p:dict):
    with db(True) as c:
        u=user(request,c,LEADS,True); a=item(c,"approvals",id)
        decision=p.get("decision")
        if decision not in ("Approved","Rejected"): raise HTTPException(422,"Invalid decision")
        if a["status"]!="pending": raise HTTPException(409,"Already decided")
        c.execute("UPDATE approvals SET status=?,decided_by=?,decided_at=? WHERE id=?",(decision,u["name"],now(),id))
        run_event(c,a["run_id"],decision+" by "+u["name"])
        if decision=="Approved":
            c.execute("UPDATE runs SET status='Running' WHERE id=?",(a["run_id"],))
            advance(c,a["run_id"])
        else: c.execute("UPDATE runs SET status='Rejected',finished_at=? WHERE id=?",(now(),a["run_id"]))
        audit(c,u["name"],"Approval "+decision.lower(),a["title"]); return {"ok":True}

@app.post("/api/notifications/read")
def read_notifications(request:Request):
    with db(True) as c:
        u=user(request,c,write=True)
        c.execute("UPDATE notifications SET is_read=1 WHERE user_id=?",(u["id"],)); return {"ok":True}

@app.post("/api/users")
def create_user(request:Request,p:dict):
    with db(True) as c:
        u=user(request,c,("admin",),True)
        name=required(p.get("name"),"name"); email=required(p.get("email"),"email",254).lower(); password=p.get("password"); role=p.get("role")
        if "@" not in email or role not in ("admin","manager","employee") or not isinstance(password,str) or not 10<=len(password)<=128: raise HTTPException(422,"Supply email, role and password (10–128 characters)")
        if one(c,"SELECT id FROM users WHERE email=?",(email,)): raise HTTPException(409,"Email already exists")
        id=c.execute("INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)",(name,email,pw_hash(password),role)).lastrowid
        audit(c,u["name"],"User created",name+" · "+role); return {"id":id}

@app.post("/api/password")
def change_password(request:Request,p:dict):
    with db(True) as c:
        u=user(request,c,write=True); old=p.get("old"); new=p.get("new")
        if not isinstance(old,str) or not isinstance(new,str) or not 10<=len(new)<=128 or len(old)>128: raise HTTPException(422,"New password must be 10–128 characters")
        if not verify(old,item(c,"users",u["id"])["password"]): raise HTTPException(400,"Current password is incorrect")
        c.execute("UPDATE users SET password=? WHERE id=?",(pw_hash(new),u["id"]))
        c.execute("DELETE FROM sessions WHERE user_id=? AND token<>?",(u["id"],token_hash(request.cookies["opsmind_session"])))
        audit(c,u["name"],"Password updated","Account credentials"); return {"ok":True}

@app.get("/api/reports/tasks.csv")
def report(request:Request):
    with db() as c:
        user(request,c,LEADS)
        data=rows(c,"SELECT t.id,t.title,u.name AS assignee,t.priority,t.status,t.due_date,t.created_at FROM tasks t JOIN users u ON u.id=t.assignee ORDER BY t.id")
    buf=io.StringIO(); writer=csv.writer(buf); writer.writerow(["ID","Title","Assignee","Priority","Status","Due date","Created at"])
    def safe(v): return "'"+v if isinstance(v,str) and v[:1] in ("=","+","-","@","\t","\r","\n") else v
    writer.writerows([[safe(v) for v in r.values()] for r in data])
    return StreamingResponse(iter([buf.getvalue()]),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=opsmind_tasks.csv"})

@app.get("/api/reports/tasks.xlsx")
def report_excel(request:Request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    with db() as c:
        user(request,c,LEADS)
        data=rows(c,"SELECT t.id,t.title,u.name AS assignee,t.priority,t.status,t.due_date,t.created_at FROM tasks t JOIN users u ON u.id=t.assignee ORDER BY t.id")
    wb=Workbook(); ws=wb.active; ws.title="Tasks"
    ws.append(["ID","Title","Assignee","Priority","Status","Due date","Created at"])
    for cell in ws[1]:
        cell.font=Font(color="FFFFFF",bold=True); cell.fill=PatternFill("solid",fgColor="5549DE")
    for row in data:
        ws.append(["'"+v if isinstance(v,str) and v[:1] in ("=","+","-","@") else v for v in row.values()])
    ws.freeze_panes="A2"; ws.auto_filter.ref=ws.dimensions
    for col,width in zip("ABCDEFG",(10,46,25,15,20,16,26)): ws.column_dimensions[col].width=width
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return StreamingResponse(out,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":"attachment; filename=opsmind_tasks.xlsx"})

if __name__=="__main__":
    import uvicorn
    uvicorn.run(app,host="127.0.0.1",port=8000)
