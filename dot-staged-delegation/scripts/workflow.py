"""Serial stage scheduler. No remote APIs or implicit execution of task attachments."""
import os
import re
import secrets
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bridge import (VERSION, TEMPLATES, digest, diff, encode, identifier, now, pack,
                    public, read, require, save, scan, under, within)


def moment(value):
    t = datetime.fromisoformat(value)
    require(t.tzinfo is not None, "时间须包含 UTC 偏移")
    return t


def email_policy(c):
    """Render notification intent only. Recipients and authority stay with dot."""
    options = c.get("email", {})
    require(isinstance(options, dict) and set(options) <= {"on_finish", "on_alert"}
            and all(type(v) is bool for v in options.values()),
            "email 仅支持布尔开关 on_finish、on_alert，收件人请在调度端确认")
    finish = "开启" if options.get("on_finish") else "关闭"
    alert = "开启" if options.get("on_alert") else "关闭"
    return f"完成邮件{finish}，异常邮件{alert}。"


def access_summary(stage, stop):
    """Validate the declared scope, never infer permission from a plan."""
    mode = stage.get("access", "unknown")
    require(mode in ("unknown", "local", "public", "disclose"), "未知访问类型")
    require(type(stage.get("attended", False)) is bool, "attended 必须为布尔值")
    if mode != "disclose":
        require("disclosure" not in stage, "外发范围须搭配 disclose")
        return {"unknown":"待核实", "local":"本地", "public":"公开查询"}[mode]
    x = stage.get("disclosure")
    require(isinstance(x, dict) and set(x) == {"host","fields","limit","unit","purpose","until"},
            "请列明外发接收域名、字段、数量上限、单位、用途和截止时间")
    require(all(isinstance(x[k], str) and x[k].strip() and x[k].isprintable()
                and "{{" not in x[k] for k in x if k != "limit"), "外发范围须为已填写的单行文本")
    label = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    require(len(x["host"]) <= 253 and re.fullmatch(rf"(?:{label}\.)+{label}", x["host"]),
            "接收方须为单一完整域名")
    require(type(x["limit"]) is int and x["limit"] > 0 and moment(x["until"]) <= moment(stop),
            "外发数量须为正整数且授权截止不能晚于停派线")
    return (f'{x["host"]}，{x["fields"]}，最多 {x["limit"]} {x["unit"]}，'
            f'用于{x["purpose"]}，截至 {x["until"]}')


def needs_attention(stage):
    return stage.get("attended", False) or stage.get("access","unknown") in ("disclose","unknown")


TIERS = {"low": "低", "normal": "中", "high": "高"}


def model_map(c):
    models = c.get("models", {})
    require(isinstance(models, dict) and set(models) <= TIERS.keys()
            and all(isinstance(v, str) and v.strip() and v.isprintable()
                    and "{{" not in v and len(v) <= 100 for v in models.values()),
            "models 只接受 low、normal、high 对应的单行模型与推理档位")
    return models


def recommend(stage):
    """The planner assesses the work. Never infer difficulty from runtime or size."""
    facts = stage.get("difficulty")
    keys = {"procedure_ready", "objective_checks", "critical_judgment"}
    if "difficulty" in stage:
        require(isinstance(facts, dict) and set(facts) == keys
                and all(type(v) is bool for v in facts.values()), "difficulty 需完整填写三个布尔值")
    else:
        require(stage["tier"] != "auto", "自动推荐缺少 difficulty")
    if stage["autonomy"] == "C":
        return "high", "授权自主探索，需要比较方法并判断停止条件"
    if not facts:
        return stage["tier"], "沿用既定档位，缺少难度评估"
    if facts["critical_judgment"]:
        return "high", "涉及关键决策、复杂归因或结论可靠性"
    if not facts["procedure_ready"]:
        return "normal", "目标明确，需要设计或修改实现"
    if not facts["objective_checks"]:
        return "normal", "已有流程，仍需判断结果是否合格"
    return "low", "已有可复用流程，结果可按固定标准验收"


def tier_preview(c):
    models = model_map(c)
    rows = []
    for stage in c["stages"]:
        requested = stage["tier"]
        require(requested in (*TIERS, "auto"), "未知执行档位")
        require(stage["autonomy"] in ("B", "C") and type(stage["review"]) is bool,
                "检查阶段自治等级和复核开关")
        suggested, reason = recommend(stage)
        selected = suggested if requested == "auto" else requested
        rows.append(dict(stage=stage["id"], batch=stage["batch"], recommended=suggested,
                         tier=selected, reason=reason, model=models.get(selected),
                         review_tier="high" if stage["review"] else None))
    return rows


def validate(c):
    require(c["version"] == VERSION, "不兼容的计划版本")
    email_policy(c)
    model_map(c)
    for key in ("workspace", "machine", "run_id"):
        identifier(c[key])
    require(c["mode"] in ("execute", "optimize", "explore"), "未知任务类型")
    require(type(c["independent"]) is bool, "independent 必须是布尔值")
    for key in ("max_extra", "poll_minutes"):
        require(type(c[key]) is int and c[key] >= int(key == "poll_minutes"), "检查预算或巡检间隔")
    stop = moment(c["stop"])
    if c.get("heavy_stop"):
        require(moment(c["heavy_stop"]) <= stop, "禁派重活时间晚于停派时间")
    if c.get("close"):
        require(stop <= moment(c["close"]), "收尾时间早于停派")
    scopes = c["create"] + c["edit"] + c["protect"]
    require(c["create"] or c["edit"], "须限定业务写入范围")
    for i, s in enumerate(scopes):
        require(public(s) and all(not within(s, other) and not within(other, s)
                                   for other in scopes[:i]), "路径重叠或受保护: " + s)
    for alias in c["inputs"]:
        identifier(alias)
    stages, batches, outputs = set(), set(), set()
    previous = None
    for s in c["stages"]:
        access_summary(s, c["stop"])
        sid, batch = identifier(s["id"]), identifier(s["batch"])
        require(sid not in stages and set(s["depends"]) <= stages, "阶段重复或依赖未排在前面")
        require(s["autonomy"] in ("B","C") and s["tier"] in tuple(TIERS)
                and s["priority"] in ("required","enhance","optional"), "检查权限、档位或优先级")
        if "difficulty" in s:
            recommend(s)
        require(type(s["review"]) is bool and type(s["heavy"]) is bool and
                type(s["minutes"]) is int and s["minutes"] > 0, "阶段需注明复核、资源和预计分钟")
        if batch in batches:
            require(previous["batch"] == batch and previous["tier"] == s["tier"]
                    and not previous["review"], "同批阶段必须连续、同档，复核后另起批次")
        require(s["outputs"] and s["checks"] and len(set(s["checks"])) == len(s["checks"]),
                "每阶段需要产物和明确的检查项")
        for check in s["checks"]:
            identifier(check)
        for path in s["outputs"]:
            require(public(path) and path.casefold() not in outputs
                    and any(within(path, p) for p in c["create"] + c["edit"]),
                    "输出越界或重复: "+path)
            outputs.add(path.casefold())
        previous = s
        stages.add(sid)
        batches.add(batch)
    require(stages, "计划为空")
    return c


def prepare(plan, confirmed, dest=None, target_root=None, target_package=None, manual=False):
    require(confirmed, "先展示确认页并由用户确认")
    c = read(plan/"task_config.json")
    rows = tier_preview(c)
    automatic = any(s["tier"] == "auto" for s in c["stages"])
    for stage, row in zip(c["stages"], rows):
        stage["tier"] = row["tier"]
    validate(c)
    spec = (plan/"TASK_SPEC.md").read_text(encoding="utf-8-sig")
    require(spec.strip() and "{{" not in spec, "请先填写完整任务书")
    require(not target_package or dest, "指定接收包路径时须同时生成 ZIP")
    if automatic:
        # Freeze before hashing so execution never reselects an approved tier.
        save(plan/"task_config.json", c)
    models = model_map(c)
    mapping = "，".join(f"{key}={label}档" + (f"（{models[key]}）" if key in models else "")
                       for key, label in TIERS.items())
    assignments = "、".join(row["stage"]+"="+row["tier"]+
                           (" + high 复核" if row["review_tier"] else "") for row in rows)
    files = {k:plan/k for k in ("task_config.json","TASK_SPEC.md")}
    for name in ("dot_dispatch.txt","agent_start.txt"):
        text = (TEMPLATES/name).read_text(encoding="utf-8")
        for key in ("run_id","workspace","machine","stop","poll_minutes"):
            text = text.replace("{{"+key+"}}", str(c[key]))
        text = text.replace("{{email_policy}}", email_policy(c))
        text = text.replace("{{tier_map}}", mapping).replace("{{assignments}}", assignments)
        save(plan/name, text)
        files[name] = plan/name
    attach = under(plan, "attachments")
    if attach.exists():
        for p in attach.rglob("*"):
            key = p.relative_to(plan).as_posix()
            if p.is_file():
                files[key] = under(plan,key)
    ident = {k:c[k] for k in ("run_id","workspace","machine")}
    ident["plan_sha256"] = digest(files["task_config.json"])
    ident["spec_sha256"] = digest(files["TASK_SPEC.md"])
    result = pack(dest, "task", ident, files) if dest else ident
    # Bind the final archive digest outside the archive to avoid self-reference.
    first = c["stages"][0]
    direct = manual or any(s["batch"] == first["batch"] and needs_attention(s) for s in c["stages"])
    source = (f"接收包 {target_package or dest.name}，先比对 SHA-256 {digest(dest)}，"
              "一致后用本机 unpack 解到全新目录" if dest else f"使用本机计划 {plan.resolve()}")
    scopes = "；".join(s["id"]+" "+access_summary(s,c["stop"])+("（需在场）" if s.get("attended") else "")
                      for s in c["stages"]
                      if s.get("access") != "local" or s.get("attended"))
    start = (f'{target_root or c["workspace"]}，{source}。首批 {first["batch"]} / '
             f'{first["id"]} / {first["tier"]}，停派 {c["stop"]}。'
             f'首批执行模型与档位 {models.get(first["tier"], TIERS[first["tier"]]+"档，按任务书核实")}。'
             f'本轮待核对范围（不自动授权）包括 {scopes or "仅本地处理"}。')
    if direct:
        prompt = "【先给执行端，需在场或范围待核实】\n"+start+"\n"+(plan/"agent_start.txt").read_text(encoding="utf8")
        prompt += "\n【再给 dot，可紧接着发送】\n首批由用户启动，只建立唯一巡检，不代开首批。\n"
    else:
        prompt = ("【给 dot】请在本轮启动与建表授权明确后建立唯一巡检，确认成功再新开一个执行对话，"
                  "仅派首批一次。已有同轮任务、派发记录或结果不明时只核查，不重发。转交以下内容：\n"
                  + start+"\n"+(plan/"agent_start.txt").read_text(encoding="utf8")+"\n【dot 巡检规则】\n")
    schedule = (f'根目录或工作区别名 {target_root or c["workspace"]}，'
                f'状态文件 delegation/runs/{c["run_id"]}/STATUS.json，'
                f'重活截止 {c.get("heavy_stop") or c["stop"]}，收尾 {c.get("close") or "按任务书"}。\n')
    later = [s["id"] for s in c["stages"] if s["batch"]!=first["batch"] and needs_attention(s)]
    if later:
        schedule += "需用户直接接手的后续阶段 "+", ".join(later)+"。提前提醒，到该阶段只通知，不自动派发。\n"
    save(plan/"launch.txt", prompt+schedule+(plan/"dot_dispatch.txt").read_text(encoding="utf8"))
    return result


@contextmanager
def mutex(run, name="mutex"):
    """Short OS mutex on state changes, separate persistent claim for agent work."""
    with (run/"runtime"/name).open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def snapshot(root, c):
    return scan(root, scopes=c["create"]+c["edit"]+c["protect"], hashes=True)


def init_run(plan, root, run, paths, machine, workspace):
    c = validate(read(plan/"task_config.json"))
    spec = (plan/"TASK_SPEC.md").read_text(encoding="utf-8-sig")
    require(spec.strip() and "{{" not in spec, "任务书未完成")
    index=plan/"_package.json"
    if index.exists():
        meta=read(index)
        require(meta["kind"]=="task" and meta["identity"]["run_id"]==c["run_id"], "任务包标识不符")
        for name,h in meta["files"].items():
            require(digest(under(plan,name))==h,"解包后文件已变化: "+name)
    require(c["machine"] == machine and c["workspace"] == workspace and run.name == c["run_id"],
            "机器、工作区或任务编号不匹配")
    root = root.resolve(strict=True)
    require(root in run.resolve().parents, "管理目录须在工作区内")
    rel = run.resolve().relative_to(root).as_posix()
    under(root, rel)
    for k in c["create"]+c["edit"]+c["protect"]:
        p = under(root,k)
        require(not within(rel,k) and not within(k,rel), "业务范围与任务管理目录重叠")
        if k in c["create"]:
            require(not p.exists(), "新增位置已存在，请重新核查: "+k)
        else:
            require(p.exists(), "待修改或受保护的资产缺失: "+k)
    require(set(paths)==set(c["inputs"]), "路径表与输入标识不一致")
    for name in c["inputs"]:
        p = under(root, paths[name])
        require(public(paths[name]) and p.exists(), "输入缺失或受保护: "+name)
        if p.is_file():
            with p.open("rb") as f:
                f.read(1)
        else:
            with os.scandir(p) as it:
                next(it, None)
    first = snapshot(root,c)
    require(not first["errors"], "基线存在读取异常，请先核实")
    run.mkdir(parents=True, exist_ok=False)
    for folder in ("runtime","verification","decisions","logs"):
        (run/folder).mkdir()
    frozen = {}
    for name in ("task_config.json","TASK_SPEC.md","dot_dispatch.txt","agent_start.txt"):
        shutil.copyfile(under(plan,name),run/name)
        frozen[name] = digest(run/name)
    attached=under(plan,"attachments")
    if attached.is_dir():
        for source in attached.rglob("*"):
            if source.is_file():
                key=source.relative_to(plan).as_posix()
                require(public(key), "附件含受保护项")
                dest=under(run,key)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(under(plan,key),dest)
                frozen[key]=digest(dest)
    save(run/"baseline.json", first)
    save(run/"paths.json", dict(root=str(root), inputs=paths))
    for name in ("baseline.json","paths.json"):
        frozen[name] = digest(run/name)
    state = dict(revision=0, frozen=frozen, done=[], blocked=[], extra=[], attempts={}, retries={},
                 escalated=[], reviewed=[], owner=None, events=[], stage=c["stages"][0]["id"],
                 action="dispatch_next", role="execute", reason="已初始化", changed=now())
    commit(run,c,state,"已建立本轮基线")


def current(c,d):
    return next(s for s in c["stages"] if s["id"]==d["stage"])


def load(run):
    d = read(run/"runtime"/"ledger.json")
    for name, h in d["frozen"].items():
        require(digest(under(run,name))==h, "冻结文件发生变化，暂停: "+name)
    c = read(run/"task_config.json")
    c["stages"].extend(item["stage"] for item in d["extra"])
    return validate(c), d


def commit(run,c,d,message,advance=True):
    t = now()
    s = current(c,d)
    sid = s["id"]
    if advance:
        d["revision"] += 1
    d["changed"] = t
    if message:
        message = " ".join(message.split())[:240]
        d["progress"] = message
        d["last_progress"] = t
    owner = d["owner"]
    status = dict(run_id=c["run_id"], revision=d["revision"], batch=s["batch"],
                  stage=sid, attempt=d["attempts"].get(sid,0),
                  state="running" if owner else "released", last_heartbeat=t,
                  last_progress=d["last_progress"], action=d["action"], role=d["role"],
                  tier="high" if d["role"] in ("review","consult") else s["tier"],
                  reason=d["reason"], stop=c["stop"], heavy=s["heavy"], minutes=s["minutes"],
                  heavy_stop=c.get("heavy_stop"), close=c.get("close"))
    status["planned_model"] = c.get("models", {}).get(status["tier"])
    status["awaiting_first_claim"] = not d["attempts"] and not owner and not d["events"]
    status["blocked"] = list(d["blocked"])
    status["block_reasons"] = {e["stage"]:e["reason"] for e in d["events"]
                               if e["stage"] in d["blocked"] and e.get("reason")}
    status["access"] = s.get("access", "unknown")
    status["attended"] = s.get("attended", False)
    status["needs_attention"] = needs_attention(s)
    save(run/"runtime"/"ledger.json",d)
    with (run/"heartbeat.log").open("a",encoding="utf-8") as f:
        print(t, sid, status["attempt"], d["action"], message or "heartbeat",file=f)
    lines=[f"# {c['run_id']} · {sid} / {s['batch']}", "最近进展 "+d["progress"],
           "状态 "+status["state"]+" · "+d["action"]+" · "+d["role"],"更新时间 "+t,
           "接手先读 TASK_SPEC.md、STATUS.json，核对执行权与断点。"+d["reason"],
           "", "## 阶段", "完整历史见 runtime/ledger.json 与 verification/。"]
    for stage in c["stages"][:45]:
        i=stage["id"]
        tag="通过" if i in d["done"] else "受阻" if i in d["blocked"] else "当前" if i==sid else "未执行"
        lines.append(f"- {i} {tag}")
    lines += ["","## 已验收资产（详见任务配置）"]
    lines += ["- "+i["id"]+" · "+", ".join(i["outputs"][:2]) for i in c["stages"] if i["id"] in d["done"]][-15:]
    lines += ["","## 最近检查"]
    lines += ["- "+e["stage"]+" "+e["result"]+" "+e.get("evidence","") for e in d["events"][-5:]]
    save(run/"PROGRESS.md","\n".join(lines)+"\n")
    save(run/"STATUS.json",status)
    return status


def check_time(c,s):
    t=datetime.now(timezone.utc)
    require(t < moment(c["stop"]), "已过停派线")
    if s["heavy"] and c.get("heavy_stop"):
        require(t < moment(c["heavy_stop"]), "已过重活线")
    if c.get("close"):
        require(t+timedelta(minutes=s["minutes"]) <= moment(c["close"]), "预计无法按时收尾")


def check_disclosure_time(stage):
    if stage.get("access") == "disclose":
        require(datetime.now(timezone.utc) < moment(stage["disclosure"]["until"]), "外发期限已过，暂停核实")


def claim(run,c,d,revision,agent,access_checked=False):
    require(not d["owner"] and d["revision"]==revision and d["action"] in
            ("dispatch_next","resume","escalate"),"已领取、旧指令或不可派发")
    s = current(c,d)
    require(set(s["depends"]) <= set(d["done"]), "上游未通过")
    if d["role"] == "execute":
        check_disclosure_time(s)
    check_time(c,s)
    if s.get("attended") or s.get("access") == "disclose":
        require(access_checked, "须先核实本轮实际授权和在场条件，再用 --access-checked")
    for e in d["events"]:
        if e["result"]=="passed" and (e["stage"] in d["done"] or
                (d["role"]=="review" and e["stage"]==s["id"])):
            for key,record in read(run/e["evidence"])["assets"].items():
                require(digest(under(root_of(run),key))==record["sha256"],
                        "上游产物已变更，先核对: "+key)
    if d["role"]=="review":
        require(agent not in [e.get("agent") for e in d["events"] if e["stage"]==s["id"]
                and e.get("role")!="review"], "请用独立对话复核")
    token=secrets.token_hex(12)
    d["owner"]=dict(token=token, agent=agent, since=now())
    d["attempts"][s["id"]]=d["attempts"].get(s["id"],0)+1
    d["action"], d["reason"]="wait","执行端持有本阶段"
    d["events"].append(dict(stage=s["id"],result="claim",agent=agent,role=d["role"],at=now(),
                            access_checked=access_checked))
    commit(run,c,d,"领取阶段，核实输入与上次断点")
    return {"token":token, "stage":s["id"], "role":d["role"]}


def owned(d,token):
    require(d["owner"] and token and secrets.compare_digest(d["owner"]["token"],token),
            "无有效执行权")


def root_of(run):
    return Path(read(run/"paths.json")["root"]).resolve(strict=True)


def changes(run,c):
    after=snapshot(root_of(run),c)
    delta=diff(read(run/"baseline.json"),after)
    suspect=[p for names in delta.values() for p in names if any(within(p,k) for k in c["protect"])]
    delta.update(protected_changes=suspect, errors=after["errors"], skipped=after["skipped"])
    return delta,after


def decide_next(c,d):
    for s in c["stages"]:
        if s["id"] not in d["done"]+d["blocked"] and set(s["depends"]) <= set(d["done"]):
            d.update(stage=s["id"], action="dispatch_next",role="execute",reason="核对时间后领取下一阶段")
            return
    if d["blocked"]:
        d.update(action="pause_human",reason="存在受阻阶段，无可独立推进的工作")
    else:
        d.update(action="finish",reason="阶段完成，核对交付清单并收尾")


def settle(run,c,d,result,why,evidence="",global_stop=False):
    s=current(c,d)
    sid=s["id"]
    role=d["role"]
    d["owner"]=None
    d["reason"]=" ".join(why.split())[:160]
    d["events"].append(dict(stage=sid,role=role,result=result,evidence=evidence,at=now(),reason=d["reason"]))
    if result=="passed":
        if s["review"] and role!="review":
            d.update(action="dispatch_next",role="review",reason="待独立复核，暂不放行下游")
        else:
            if role=="review":
                d["reviewed"].append(sid)
            d["done"].append(sid)
            decide_next(c,d)
    elif result in ("error","interrupted") and not d["retries"].get(sid) and role!="consult":
        d["retries"][sid]=1
        d["action"]="resume"
    elif result in ("quality","error") and s["tier"]!="high" and sid not in d["escalated"] and role=="execute":
        d["escalated"].append(sid)
        d.update(action="escalate", role="consult")
    else:
        d["blocked"].append(sid)
        d["action"]="pause_human"
        if c["independent"] and not global_stop:
            decide_next(c,d)
    return commit(run,c,d,why)


def append_stage(run,c,d,item,decision):
    s=current(c,d)
    require(s["autonomy"]=="C" and d["role"]!="review" and len(d["extra"])<c["max_extra"],
            "未开放探索或已用尽追加预算")
    require(s["id"] in item["depends"] and item["priority"]=="optional" and
            item["batch"] not in {i["batch"] for i in c["stages"]}, "追加实验须依赖本阶段并独立成批")
    require(item["autonomy"]=="B", "追加实验不可递归扩展")
    if item["tier"] == "auto":
        item["tier"] = recommend(item)[0]
    check_time(c,item)
    path=under(run/"decisions",decision)
    require(path.is_file() and path.stat().st_size, "缺少追加计划依据")
    validate(dict(c, stages=c["stages"]+[item]))
    d["extra"].append(dict(stage=item, decision=decision, parent=s["id"]))
    d["frozen"]["decisions/"+decision]=digest(path)
    return commit(run,c,d,"登记探索分支 "+item["id"],False)


def verify(run,c,d,script,decision,timeout):
    """Only explicitly selected, locally reviewed verifier files. Never launch from archives."""
    s=current(c,d)
    sid=s["id"]
    root=root_of(run)
    p=under(run/"verification",script)
    require(p.is_file() and p.suffix==".py", "请选择已审阅的本地 Python 验收脚本")
    name="verification/{}_attempt_{:02d}".format(sid,d["attempts"][sid])
    report=name+".json"
    require(not (run/report).exists(), "本次检查已有结果")
    before=digest(p)
    args=[sys.executable,"-B",str(p),str(root),str(run),sid]
    res=subprocess.run(args,cwd=root,capture_output=True,timeout=timeout,
                       env=dict(os.environ,PYTHONUTF8="1"))
    save(run/(name+".stderr.log"),res.stderr.decode("utf-8",errors="replace"))
    import json
    try:
        data=json.loads(res.stdout.decode("utf-8-sig"))
    except (ValueError,UnicodeError):
        data={}
    require(isinstance(data,dict), "验收输出须为 JSON 对象")
    checks=data.get("checks",{})
    valid=(res.returncode==0 and isinstance(checks,dict) and set(checks)==set(s["checks"])
           and all(type(v) is bool for v in checks.values()) and type(data.get("guard")) is bool
           and type(data.get("quality")) is bool and isinstance(data.get("metrics"),dict)
           and bool(data["metrics"]) and digest(p)==before)
    delta,after=changes(run,c)
    unsafe=bool(delta["protected_changes"] or delta["errors"]) or data.get("guard") is False
    for e in d["events"]:
        if e["stage"] in d["done"] and e["result"]=="passed":
            for key,meta in read(run/e["evidence"])["assets"].items():
                if after["files"].get(key)!=meta:
                    delta["protected_changes"].append(key)
                    unsafe=True
    assets={k:after["files"].get(k) for k in s["outputs"]}
    ready=all(v and v["bytes"]>0 for v in assets.values())
    if unsafe:
        result="guard"
    elif not valid or not ready or not all(checks.values()):
        result="error"
    elif not data["quality"]:
        result="quality"
    else:
        result="passed"
    if not unsafe and (d["role"]=="consult" or data.get("adjusted")):
        require(decision, "会诊或方法调整需提供决策记录")
    if decision:
        note=under(run/"decisions",decision)
        require(note.is_file() and note.stat().st_size, "决策记录为空")
        key="decisions/"+decision
        d["frozen"][key]=digest(note)
    if d["role"]=="review":
        prior=next(e for e in reversed(d["events"]) if e["stage"]==sid and e["result"]=="passed")
        record=read(run/prior["evidence"])
        if record["assets"]!=assets or record["script_hash"]==before:
            result="guard"
    record=dict(stage=sid,role=d["role"],result=result,generated_by_script=True,at=now(),
                script=script,script_hash=before,returncode=res.returncode,observed=data,
                assets=assets,decision=decision,protected_changes=delta["protected_changes"],
                errors=delta["errors"])
    save(run/report,record)
    shutil.copyfile(p,run/(name+".py"))
    d["frozen"][name+".py"]=digest(run/(name+".py"))
    d["frozen"][report]=digest(run/report)
    return settle(run,c,d,result,"验收 "+result+" · "+report,report,result=="guard")
