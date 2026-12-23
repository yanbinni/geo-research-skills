"""Offline black-box tests. All run artifacts stay in temporary directories."""
import ast
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

SKILL = Path(os.environ.get("DOT_SKILL", Path(__file__).parent/"dot-staged-delegation")).resolve()
CLI = SKILL/"scripts"/"delegate.py"
T = SKILL/"assets"/"templates"


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data,str) else json.dumps(data), encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def iso(minutes):
    return (datetime.now(timezone.utc)+timedelta(minutes=minutes)).isoformat()


class TestSkill(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p=Path(tmp.name)
        self.root=self.p/"工作区"
        self.source=self.root/"inputs/source.csv"
        put(self.source, "id\n1\n2\n")
        put(self.root/".env", "do-not-send")
        self.plan=self.p/"plan"
        self.cli("draft", self.plan)
        self.config=read(self.plan/"task_config.json")
        self.config.update(stop=iso(240), protect=["inputs/source.csv"])
        put(self.plan/"TASK_SPEC.md", "# CSV 行数与字段校验\nS01")
        self.runpath=self.root/"delegation/runs/demo_01"
        self.output=self.root/"outputs/demo_01/result.csv"
        self.stage=self.config["stages"][0]

    def cli(self,*args,fail=False):
        result=subprocess.run([sys.executable,"-B",str(CLI),*map(str,args)],
                              capture_output=True,text=True,encoding="utf-8",timeout=30,
                              env=dict(os.environ,PYTHONUTF8="1",PYTHONIOENCODING="utf-8"))
        self.assertNotIn("Traceback",result.stderr, (args,result.stderr))
        if fail:
            self.assertNotEqual(result.returncode,0,args)
            return result.stderr
        self.assertEqual(result.returncode,0,(args,result.stderr))
        return json.loads(result.stdout)

    def init(self,transport=False):
        put(self.plan/"task_config.json",self.config)
        plan=self.plan
        if transport:
            z=self.p/"TASK_PACKAGE.zip"
            self.cli("plan",plan,"--confirmed","--zip",z)
            plan=self.p/"worker"
            self.cli("unpack",z,"--kind","task","--out",plan)
        else:
            self.cli("plan",plan,"--confirmed")
        args=["init",plan,"--machine","worker","--workspace","example","--paths",self.plan/"paths.json",
              "--root",self.root,"--approved"]
        self.cli(*args)
        self.cli(*args,fail=True)
        put(self.runpath/"verification/first.py",(T/"verify_example.py").read_text(encoding="utf-8"))

    def claim(self,rev=1,fail=False):
        result=self.cli("claim",self.runpath,"--agent","chat"+str(rev),"--revision",rev,fail=fail)
        if not fail:
            self.token=result["token"]
        return result

    def act(self,cmd,*args,fail=False):
        return self.cli(cmd,self.runpath,"--token",self.token,*args,fail=fail)

    def test_compatibility(self):
        for file in SKILL.rglob("*.py"):
            ast.parse(file.read_text(encoding="utf-8"),feature_version=(3,9))

    def launch(self,*args):
        put(self.plan/"task_config.json",self.config)
        self.cli("plan",self.plan,"--confirmed",*args)
        return (self.plan/"launch.txt").read_text(encoding="utf8")

    def test_recommend_readonly(self):
        cases = [(True, True, False, "B", "low"), (False, True, False, "B", "normal"),
                 (True, False, False, "B", "normal"), (True, True, True, "B", "high"),
                 (True, True, False, "C", "high")]
        for i, (ready, checks, critical, autonomy, expected) in enumerate(cases):
            stage = dict(self.stage, id=f"S{i}", batch=f"B{i}", autonomy=autonomy,
                         difficulty=dict(procedure_ready=ready, objective_checks=checks,
                                         critical_judgment=critical), heavy=True, minutes=120)
            self.config["stages"] = [stage]
            path = self.plan/"task_config.json"
            put(path, self.config)
            before = path.read_bytes()
            row, = self.cli("recommend", self.plan)
            self.assertEqual((row["tier"],row["recommended"]), (expected,expected))
            self.assertTrue(row["reason"])
            self.assertEqual(before, path.read_bytes())
            self.assertFalse((self.plan/"launch.txt").exists())

    def test_models_and_freeze(self):
        self.config["models"] = dict(low="L-demo",normal="M-demo",high="H-demo")
        self.stage["review"] = True
        self.init(True)
        msg = (self.plan/"launch.txt").read_text(encoding="utf8")
        self.assertTrue(all(m in msg for m in self.config["models"].values()))
        for folder in (self.plan,self.p/"worker",self.runpath):
            self.assertEqual(read(folder/"task_config.json")["stages"][0]["tier"],"low")
        s = self.cli("status",self.runpath)
        self.assertEqual((s["tier"],s["planned_model"]),("low","L-demo"))
        self.claim()
        put(self.output,"id\n1\n2\n")
        s = self.act("verify","--script","first.py")
        self.assertEqual((s["role"],s["tier"],s["planned_model"]),("review","high","H-demo"))
        self.claim(3)
        s = self.act("issue","--type","quality","--reason","证据不足","--writers-stopped")
        self.assertEqual(s["action"],"pause_human")

    def test_override_recommendation(self):
        self.stage["tier"] = "normal"
        put(self.plan/"task_config.json", self.config)
        row, = self.cli("recommend",self.plan)
        self.assertEqual((row["recommended"],row["tier"]),("low","normal"))
        self.init()
        self.assertEqual(self.cli("status",self.runpath)["tier"],"normal")

    def test_legacy_tiers(self):
        self.config.pop("models")
        self.stage.pop("difficulty")
        self.stage["tier"]="normal"
        self.config["stages"].append(dict(self.stage,id="S02",batch="B02",tier="high",
                                          outputs=["outputs/demo_01/next.csv"]))
        self.init()
        self.assertEqual(self.cli("status",self.runpath)["tier"],"normal")
        self.claim()
        put(self.output,"id\n1\n2\n")
        self.assertEqual(self.act("verify","--script","first.py")["tier"],"high")

    def test_bad_tier_inputs(self):
        for change in (dict(tier="unknown"),dict(difficulty={}),dict(difficulty=None),
                       dict(difficulty=dict(self.stage["difficulty"],procedure_ready="true"))):
            put(self.plan/"task_config.json",dict(self.config,stages=[dict(self.stage,**change)]))
            self.cli("plan",self.plan,"--confirmed",fail=True)
        for models in ({"low":"X\nY"},{"lower":"L"}):
            put(self.plan/"task_config.json",dict(self.config,models=models))
            self.cli("plan",self.plan,"--confirmed",fail=True)
        self.stage.pop("difficulty")
        put(self.plan/"task_config.json",self.config)
        self.cli("recommend",self.plan,fail=True)
        self.assertFalse((self.plan/"launch.txt").exists())

    def test_mixed_tier_batch(self):
        self.config["stages"].append(dict(self.stage,id="S02",tier="normal",
                                          outputs=["outputs/demo_01/next.csv"]))
        put(self.plan/"task_config.json",self.config)
        self.cli("plan",self.plan,"--confirmed",fail=True)
        self.assertEqual(read(self.plan/"task_config.json")["stages"][0]["tier"],"auto")

    def test_low_retry_consult(self):
        self.init()
        self.claim()
        args = ("issue","--type","error","--reason","工程错误","--writers-stopped")
        s = self.act(*args)
        self.assertEqual((s["action"],s["tier"]),("resume","low"))
        self.claim(3)
        s = self.act(*args)
        self.assertEqual((s["action"],s["role"],s["tier"]),("escalate","consult","high"))

    def test_single_entry(self):
        z=self.p/"demo.zip"
        msg=self.launch("--zip",z,"--target-root","REMOTE_ROOT","--target-package","REMOTE_FILE")
        for item in ("【给 dot】","REMOTE_ROOT","REMOTE_FILE",hashlib.sha256(z.read_bytes()).hexdigest(),
                     "awaiting_first_claim","严禁补派","delegation/runs/demo_01/STATUS.json"):
            self.assertIn(item,msg)
        self.assertNotIn("{{",msg)
        with zipfile.ZipFile(z) as package:
            self.assertEqual(set(package.namelist()),{"_package.json","TASK_SPEC.md","task_config.json",
                                                     "agent_start.txt","dot_dispatch.txt"})
            self.assertNotIn(b"REMOTE_ROOT",package.read("dot_dispatch.txt"))

    def test_access_fallback(self):
        self.stage["access"]="public"
        self.assertIn("【给 dot】",self.launch())
        self.assertIn("先给执行端",self.launch("--manual"))
        self.stage["attended"]=True
        self.assertIn("先给执行端",self.launch())
        self.stage.pop("attended")
        self.stage.pop("access")
        self.assertIn("待核实",self.launch())
        self.init(True)
        self.assertEqual(self.cli("status",self.runpath)["access"],"unknown")

    def test_startup_reservation(self):
        self.init()
        s=self.cli("status",self.runpath)
        self.assertTrue(s["awaiting_first_claim"])
        self.claim()
        self.assertFalse(self.cli("status",self.runpath)["awaiting_first_claim"])
        self.claim(1,True)

    def disclosure(self):
        return dict(host="maps.example.org",fields="范围",limit=5,unit="窗",purpose="取图",until=iso(60))

    def test_disclosure_limits(self):
        self.stage.update(access="disclose",disclosure=self.disclosure())
        msg=self.launch()
        for item in ("先给执行端","5 窗","范围","maps.example.org","取图","不自动授权"):
            self.assertIn(item,msg)
        self.stage["disclosure"]["until"]=iso(-1)
        self.init()
        self.assertIn("外发期限",self.claim(fail=True))

    def test_invalid_scope(self):
        for bad in (dict(host="*.example.org"),dict(limit=True),dict(limit=0),dict(until=iso(250)),
                    dict(fields=""),dict(purpose="A\nB"),dict(host="https://example.org")):
            self.stage.update(access="disclose",disclosure=dict(self.disclosure(),**bad))
            put(self.plan/"task_config.json",self.config)
            self.cli("plan",self.plan,"--confirmed",fail=True)
        self.stage["access"]="local"
        put(self.plan/"task_config.json",self.config)
        self.cli("plan",self.plan,"--confirmed",fail=True)

    def test_later_disclosure(self):
        self.config["stages"].append(dict(self.stage,id="S02",batch="B02",depends=["S01"],
                access="disclose",disclosure=self.disclosure(),outputs=["outputs/demo_01/b.csv"]))
        self.assertIn("需用户直接接手的后续阶段 S02",self.launch())
        self.init(True)
        self.claim()
        put(self.output,"id\n11\n12\n")
        s=self.act("verify","--script","first.py")
        self.assertTrue(s["needs_attention"])
        self.assertIn("--access-checked",self.claim(s["revision"],True))
        result=self.cli("claim",self.runpath,"--revision",s["revision"],"--agent","direct","--access-checked")
        self.assertEqual(result["stage"],"S02")
        self.token=result["token"]
        put(self.output.parent/"b.csv","partial")
        s=self.act("issue","--type","blocked","--reason","approval_denied","--writers-stopped")
        self.assertEqual(s["action"],"pause_human")
        report=self.cli("continuation",self.runpath)
        self.assertEqual(report["checked"],self.stage["outputs"])
        self.assertEqual(report["unverified"],["outputs/demo_01/b.csv"])
        self.assertEqual(report["recheck_access"],["S02"])
        self.assertFalse(read(self.runpath/"runtime/ledger.json")["retries"])

    def test_continuation(self):
        self.init()
        self.claim()
        self.cli("continuation",self.runpath,fail=True)
        put(self.output,"partial")
        self.act("run","--exec",sys.executable,"-c","pass")
        self.act("issue","--type","blocked","--reason","approval_denied","--writers-stopped")
        ledger=self.runpath/"runtime/ledger.json"
        before=ledger.read_bytes()
        result=self.cli("continuation",self.runpath)
        self.assertEqual(result["unverified"],self.stage["outputs"])
        self.assertEqual(result["create_conflicts"],self.config["create"])
        self.assertEqual(result["reasons"],{"S01":"approval_denied"})
        self.assertFalse(read(ledger)["retries"])
        self.assertEqual(before,ledger.read_bytes())

    def test_continuation_hashes(self):
        self.init()
        self.claim()
        put(self.output,"id\n11\n12\n")
        self.act("verify","--script","first.py")
        self.assertEqual(self.cli("continuation",self.runpath)["checked"],self.stage["outputs"])
        put(self.output,"changed")
        self.assertEqual(self.cli("continuation",self.runpath)["changed"],self.stage["outputs"])

    def test_notification_modes(self):
        for finish in (False,True):
            for alert in (False,True):
                with self.subTest(finish=finish,alert=alert):
                    self.config["email"]=dict(on_finish=finish,on_alert=alert)
                    put(self.plan/"task_config.json",self.config)
                    package=self.p/f"plan_{finish}_{alert}.zip"
                    self.cli("plan",self.plan,"--confirmed","--zip",package)
                    with zipfile.ZipFile(package) as z:
                        msg=z.read("dot_dispatch.txt").decode("utf8")
                        self.assertEqual(msg,(self.plan/"dot_dispatch.txt").read_text(encoding="utf8"))
                        self.assertNotIn("{{",msg)
                        self.assertIn("完成邮件"+("开启" if finish else "关闭"),msg)
                        self.assertIn("异常邮件"+("开启" if alert else "关闭"),msg)
                        self.assertIn("保持原巡检不变",msg)
                        self.assertIn("不计离线、不消耗重试或会诊",msg)

    def test_legacy_notification_default(self):
        self.config.pop("email",None)
        self.init(True)
        self.assertIn("完成邮件关闭，异常邮件关闭",
                      (self.runpath/"dot_dispatch.txt").read_text(encoding="utf8"))
        self.assertNotIn("email",read(self.runpath/"task_config.json"))

    def test_reject_ambiguous_email_settings(self):
        for setting in ({"on_finish":"false"},{"on_alert":1},{"recipient":"private"},True,None):
            self.config["email"]=setting
            put(self.plan/"task_config.json",self.config)
            self.cli("plan",self.plan,"--confirmed","--zip",self.p/"bad.zip",fail=True)
            self.assertFalse((self.p/"bad.zip").exists())

    def test_profile(self):
        before=hashlib.sha256(self.source.read_bytes()).digest()
        out=self.p/"profile"
        self.cli("profile","--root",self.root,"--out",out,"--machine","worker",
                 "--workspace","example","--package","not-a-real-package")
        self.cli("unpack",out/"WORKSPACE_PROFILE.zip","--kind","profile","--out",self.p/"new")
        inv=read(self.p/"new/inventory.json")
        self.assertEqual(list(inv["files"]),["inputs/source.csv"])
        self.assertEqual(before,hashlib.sha256(self.source.read_bytes()).digest())
        self.assertEqual(len(list(self.root.rglob("*"))),3)

    def test_roundtrip(self):
        self.init(True)
        self.claim()
        self.claim(1,True)
        self.act("beat","--progress","回读数据")
        put(self.output,"id\n11\n12\n")
        self.assertEqual(self.act("verify","--script","first.py")["action"],"finish")
        self.act("beat",fail=True)
        h=self.p/"handback"
        self.cli("handover",self.runpath,"--out",h,"--summary",self.plan/"TASK_SPEC.md","--zip")
        self.cli("unpack",h/"HANDOVER.zip","--kind","handover","--out",self.p/"review")
        self.assertEqual(read(self.p/"review/changes.json")["added"],self.stage["outputs"])
        put(self.p/"pick.json",self.stage["outputs"])
        z=self.p/"results.zip"
        self.cli("deliver",self.runpath,"--manifest",h/"manifest.json","--selection",self.p/"pick.json","--out",z)
        self.cli("unpack",z,"--kind","results","--out",self.p/"incoming")
        self.assertEqual((self.p/"incoming"/self.stage["outputs"][0]).read_bytes(),self.output.read_bytes())
        self.cli("unpack",z,"--kind","results","--out",self.p/"incoming",fail=True)

    def test_recover_and_retry_budget(self):
        self.init()
        self.claim()
        self.cli("recover",self.runpath,"--revision",2,"--reason","仅超时",fail=True)
        self.assertEqual(self.cli("recover",self.runpath,"--revision",2,"--reason","已核对无写者",
                                  "--writers-stopped")["action"],"resume")
        self.act("beat",fail=True)
        self.claim(3)
        put(self.output,"id\n1\n")
        self.assertEqual(self.act("verify","--script","first.py")["action"],"escalate")
        self.claim(5)
        self.assertEqual(self.act("issue","--type","error","--reason","仍失败","--writers-stopped")["action"],
                         "pause_human")

    def test_review_and_downstream(self):
        self.stage["review"]=True
        self.config["stages"].append(dict(self.stage,id="S02",batch="B02",review=False,depends=["S01"],
                                           outputs=["outputs/demo_01/next.csv"]))
        self.init()
        self.claim()
        put(self.output,"id\n1\n2\n")
        self.assertEqual(self.act("verify","--script","first.py")["role"],"review")
        self.claim(3)
        self.assertEqual(self.act("verify","--script","first.py")["action"],"pause_human")
        self.assertEqual(read(self.runpath/"runtime/ledger.json")["done"],[])

    def test_guard(self):
        self.init()
        self.claim()
        put(self.source,"id\n3\n4\n")
        put(self.output,"id\n3\n4\n")
        self.assertEqual(self.act("verify","--script","first.py")["action"],"pause_human")

    def test_independent(self):
        self.config["independent"]=True
        self.config["stages"].append(dict(self.stage,id="S02",batch="B02",outputs=["outputs/demo_01/b.csv"]))
        self.init()
        self.claim()
        s=self.act("issue","--type","blocked","--reason","需补充授权","--writers-stopped")
        self.assertEqual((s["stage"],s["action"]),("S02","dispatch_next"))
        self.assertEqual(s["block_reasons"],{"S01":"需补充授权"})

    def test_exploration(self):
        self.stage["autonomy"]="C"
        self.config["max_extra"]=1
        self.init()
        self.claim()
        put(self.runpath/"decisions/add.md","补充对比，授权上限 1")
        put(self.p/"new.json",dict(self.stage,id="S02",batch="B02",autonomy="B",priority="optional",
                                   depends=["S01"],outputs=["outputs/demo_01/b.csv"]))
        args=["extend","--stage",self.p/"new.json","--decision","add.md"]
        self.act(*args)
        self.act(*args,fail=True)
        put(self.output,"id\n3\n4\n")
        self.assertEqual(self.act("verify","--script","first.py")["stage"],"S02")

    def test_deadline(self):
        self.config["stop"]=iso(-1)
        self.init()
        self.claim(fail=True)

    def test_scope(self):
        self.cli("plan",self.plan,fail=True)
        self.stage["outputs"]=["../wrong.csv"]
        put(self.plan/"task_config.json",self.config)
        self.cli("plan",self.plan,"--confirmed",fail=True)

    def test_zip(self):
        for i,key in enumerate(["../escape","/outside","C:/absolute","payload","CON","x\\name"]):
            z=self.p/(str(i)+".zip")
            with zipfile.ZipFile(z,"w") as f:
                f.writestr("_package.json",json.dumps({"version":1,"kind":"results","files":{key:"bad"}}))
                f.writestr(key,"changed")
            self.cli("unpack",z,"--kind","results","--out",self.p/"stage",fail=True)
        self.assertFalse((self.p/"stage").exists())

    def test_changes(self):
        put(self.root/"existing/old.csv","old")
        put(self.root/"existing/rewrite.csv","old")
        self.config["edit"]=["existing"]
        self.init()
        (self.root/"existing/old.csv").unlink()
        put(self.root/"existing/rewrite.csv","new")
        out=self.p/"handover"
        self.cli("handover",self.runpath,"--out",out,"--summary",self.plan/"TASK_SPEC.md")
        changes=read(out/"changes.json")
        self.assertEqual(changes["deleted"],["existing/old.csv"])
        self.assertEqual(changes["modified"],["existing/rewrite.csv"])

    def test_busy_writer(self):
        self.init()
        self.claim()
        command=[sys.executable,"-B",str(CLI),"run",str(self.runpath),"--token",self.token,
                 "--exec",sys.executable,"-c","import time;time.sleep(3)"]
        with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              env=dict(os.environ,PYTHONUTF8="1")) as proc:
            for _ in range(80):
                if (self.runpath/"runtime/child.json").is_file():
                    break
                time.sleep(.05)
            self.assertEqual(self.cli("status",self.runpath)["last_child"]["phase"],"running")
            self.cli("recover",self.runpath,"--revision",2,"--reason","测试竞争",
                     "--writers-stopped",fail=True)
            self.act("beat","--progress","写进程仍然存活")
            _,err=proc.communicate(timeout=10)
            self.assertEqual(proc.returncode,0,err)
        self.assertEqual(self.cli("status",self.runpath)["last_child"]["phase"],"exited")

    def test_reviewer(self):
        self.stage["review"]=True
        self.init()
        self.claim()
        put(self.output,"id\n1\n2\n")
        self.act("verify","--script","first.py")
        self.cli("claim",self.runpath,"--revision",3,"--agent","chat1",fail=True)
        self.claim(3)
        put(self.runpath/"verification/second.py",
            'import json,sys\nfrom pathlib import Path\n'
            's=(Path(sys.argv[1])/"outputs/demo_01/result.csv").read_text().splitlines()\n'
            'print(json.dumps(dict(checks=dict(readable=s[0]=="id",row_count=len(s)==3),'
            'metrics=dict(rows=len(s)-1),guard=True,quality=len(set(s))==3)))')
        self.assertEqual(self.act("verify","--script","second.py")["action"],"finish")
        self.assertEqual(read(self.runpath/"runtime/ledger.json")["reviewed"],["S01"])

    def test_blocking_and_negative_outcome(self):
        self.config["stages"].append(dict(self.stage,id="S02",depends=["S01"],
                                          outputs=["outputs/demo_01/b.csv"]))
        self.init()
        self.claim()
        put(self.output,"id\n1\n2\n")
        text=(T/"verify_example.py").read_text(encoding="utf-8")
        put(self.runpath/"verification/negative.py",text.replace("quality=b > 0",
            'outcome="negative_result", objective_achieved=False, quality=b > 0'))
        self.assertEqual(self.act("verify","--script","negative.py")["stage"],"S02")
        put(self.output,"id\nchanged\n")
        self.claim(3,fail=True)

    def test_b_forbids_append(self):
        self.config["max_extra"]=2
        self.init()
        self.claim()
        put(self.p/"stage.json",dict(self.stage,id="S02",batch="B02",depends=["S01"],
            priority="optional",outputs=["outputs/demo_01/b.csv"]))
        put(self.runpath/"decisions/change.md","change")
        self.act("extend","--stage",self.p/"stage.json","--decision","change.md",fail=True)


if __name__=="__main__":
    unittest.main(verbosity=2)
