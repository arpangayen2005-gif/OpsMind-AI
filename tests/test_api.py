"""Integration checks. Run: python -m unittest discover -s tests -v"""
import os, tempfile, unittest, time
from pathlib import Path

_temp=tempfile.TemporaryDirectory()
os.environ["OPSMIND_DB"]=str(Path(_temp.name)/"test.db")
from fastapi.testclient import TestClient
from app import app, db, now

class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.ctx=TestClient(app)
        self.client=self.ctx.__enter__()
        self.login("admin","Admin@12345")

    def tearDown(self):
        self.ctx.__exit__(None,None,None)

    def login(self, role, password):
        response=self.client.post("/api/login",json={"email":role+"@opsmind.local","password":password})
        self.assertEqual(response.status_code,200,response.text)
        self.csrf=response.json()["csrf"]

    def call(self,method,path,body=None,expected=200):
        r=self.client.request(method,path,json=body,headers={"X-CSRF-Token":self.csrf})
        self.assertEqual(r.status_code,expected,r.text)
        return r.json() if r.headers.get("content-type","").startswith("application/json") else r.text

    def test_login_permissions_and_csrf(self):
        self.assertEqual(self.client.get("/").status_code,200)
        self.assertEqual(self.client.post("/api/tasks",json={}).status_code,403)
        self.assertEqual(self.client.post("/api/login",json={"email":"admin@opsmind.local","password":"wrong"}).status_code,401)
        self.login("employee","Employee@12345")
        w=self.call("GET","/api/workspace")
        self.assertEqual(w["workflows"],[])
        self.assertTrue(all(t["assignee"]==3 for t in w["tasks"]))
        self.call("POST","/api/users",{},403)
        self.call("POST","/api/workflows/1/run",expected=403)
        self.call("PATCH","/api/tasks/1",{"status":"Done"},403)
        self.call("POST","/api/logout")
        self.assertEqual(self.client.get("/api/me").status_code,401)

    def test_task_lifecycle(self):
        task=self.call("POST","/api/tasks",{"title":"Check API test","assignee":3,"priority":"High","due_date":"2030-01-01"})
        self.call("PATCH","/api/tasks/"+str(task["id"]),{"status":"Review"})
        w=self.call("GET","/api/workspace")
        self.assertEqual(next(t for t in w["tasks"] if t["id"]==task["id"])["status"],"Review")
        csv=self.call("GET","/api/reports/tasks.csv")
        self.assertIn("Check API test",csv)
        import io
        from openpyxl import load_workbook
        xlsx=self.client.get("/api/reports/tasks.xlsx")
        self.assertEqual(xlsx.status_code,200)
        sheet=load_workbook(io.BytesIO(xlsx.content)).active
        self.assertTrue(any(row[1]=="Check API test" for row in sheet.values))
        self.call("DELETE","/api/tasks/"+str(task["id"]))

    def test_workflow_approval_and_rejection(self):
        workflow=self.call("POST","/api/workflows",{"name":"Integration approval","description":"Test","steps":[{"type":"task","title":"Test workflow task","assignee":3,"priority":"Medium"},{"type":"approval","title":"Test approval"},{"type":"notification","title":"Approved test message","assignee":3}],"interval_minutes":0})
        wid=workflow["id"]
        rid=self.call("POST",f"/api/workflows/{wid}/run")["run_id"]
        self.assertEqual(self.call("GET",f"/api/runs/{rid}")["run"]["status"],"Waiting approval")
        w=self.call("GET","/api/workspace")
        a=next(x for x in w["approvals"] if x["run_id"]==rid)
        self.login("manager","Manager@12345")
        self.call("POST",f"/api/approvals/{a['id']}",{"decision":"Approved"})
        self.assertEqual(self.call("GET",f"/api/runs/{rid}")["run"]["status"],"Completed")
        self.call("POST",f"/api/approvals/{a['id']}",{"decision":"Approved"},409)
        rid2=self.call("POST",f"/api/workflows/{wid}/run")["run_id"]
        w=self.call("GET","/api/workspace")
        a=next(x for x in w["approvals"] if x["run_id"]==rid2)
        self.call("POST",f"/api/approvals/{a['id']}",{"decision":"Rejected"})
        self.assertEqual(self.call("GET",f"/api/runs/{rid2}")["run"]["status"],"Rejected")
        self.login("employee","Employee@12345")
        n=self.call("GET","/api/workspace")["notifications"]
        self.assertTrue(any(x["message"]=="Approved test message" for x in n))
        self.call("POST","/api/notifications/read")
        self.assertTrue(all(x["is_read"] for x in self.call("GET","/api/workspace")["notifications"]))

    def test_scheduled_execution(self):
        wid=self.call("POST","/api/workflows",{"name":"Scheduler test","steps":[{"type":"notification","title":"Scheduled message","assignee":1}],"interval_minutes":1})["id"]
        with db(True) as c: c.execute("UPDATE workflows SET next_run=? WHERE id=?",(now(),wid))
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            w=self.call("GET","/api/workspace")
            if any(r["workflow_id"]==wid and r["status"]=="Completed" for r in w["runs"]): break
            time.sleep(.5)
        else: self.fail("Scheduled workflow did not execute")
        self.call("PATCH",f"/api/workflows/{wid}",{"enabled":False})
        self.call("POST",f"/api/workflows/{wid}/run",expected=409)

    def test_validation_and_user_admin(self):
        self.call("POST","/api/workflows",{"name":"Invalid","steps":[]},422)
        self.call("POST","/api/tasks",{"title":"Invalid","assignee":987654},422)
        self.call("POST","/api/users",{"name":"Test Member","email":"testmember@opsmind.local","role":"employee","password":"Temporary!123"})
        self.call("POST","/api/users",{"name":"Test Member","email":"testmember@opsmind.local","role":"employee","password":"Temporary!123"},409)

if __name__=="__main__": unittest.main()
