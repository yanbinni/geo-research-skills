"""CLI for portable staged delegation. Run with Python 3.9 or newer."""
import argparse
import json
import shutil
import sys
import subprocess
import os
import time
import zipfile
from contextlib import nullcontext
from pathlib import Path

from bridge import (TEMPLATES, digest, inspect_zip, now, pack, profile, public,
                    read, require, save, under, within)
from workflow import (append_stage, changes, check_disclosure_time, claim, commit, current, init_run, load, mutex,
                      owned, prepare, root_of, settle, tier_preview, validate, verify)


def run_child(run,token,command):
    """Keep a separate writer mutex until the foreground child exits."""
    require(command, "缺少要执行的前台命令")
    with mutex(run,"writer"):
        with mutex(run):
            c,d=load(run)
            owned(d,token)
            require(d["role"]!="review","复核只允许独立回读")
            check_disclosure_time(current(c,d))
            child=subprocess.Popen(command,cwd=root_of(run))
            save(run/"runtime"/"child.json",dict(pid=child.pid,started=now(),phase="running"))
        while True:
            try:
                code=child.wait(timeout=60)
                break
            except subprocess.TimeoutExpired:
                with mutex(run):
                    c,d=load(run)
                    owned(d,token)
                    commit(run,c,d,"",False)
        save(run/"runtime"/"child.json",dict(pid=child.pid,ended=now(),phase="exited",exitcode=code))
        if code:
            raise ValueError("前台任务退出码 "+str(code)+"，执行权保留，检查后自修或交回")
        return {"exitcode":code,"action":"wait"}


def handover(run,c,d,out,summary,archive):
    require(not d["owner"], "仍有执行者，先完成或安全交回")
    require(summary.is_file() and summary.stat().st_size>0, "缺少人工可读的复盘")
    delta,after=changes(run,c)
    identity={k:c[k] for k in ("machine","workspace","run_id")}
    identity["revision"]=d["revision"]
    identity["plan_sha256"]=d["frozen"]["task_config.json"]
    records={}
    for e in d["events"]:
        if e["result"]=="passed":
            records.update(read(run/e["evidence"])["assets"])
    changed=[k for k,v in records.items() if after["files"].get(k)!=v]
    stage_files={p:s["id"] for s in c["stages"] for p in s["outputs"]}
    items={k:dict(after["files"][k],stage=stage_files.get(k)) for k in
           set(delta["added"]+delta["modified"]+list(stage_files)) if k in after["files"]
           and not any(within(k,i) for i in c["protect"])}
    pending=[s["id"] for s in c["stages"] if s["id"] not in d["done"]]
    warnings=bool(changed or delta["protected_changes"] or delta["errors"])
    status="needs_review" if warnings else ("partial" if pending else "completed")
    info=dict(identity=identity,execution_status=status,done=d["done"],pending=pending,
              blocked=d["blocked"],reviewed=d["reviewed"],post_check_changes=changed,
              files=dict(sorted(items.items())),generated=now())
    update=dict(base_snapshot=c.get("base_snapshot"),scope=after["scope"],
                changed={k:after["files"][k] for k in delta["added"]+delta["modified"]},
                removed=delta["deleted"],unconfirmed=warnings or bool(after["skipped"]))
    out.mkdir(parents=True,exist_ok=False)
    header=(f"# {c['run_id']} · {status}\n\n已通过 {d['done']}，待处理 {pending}。\n\n"
            f"验收后变化 {changed}，保护范围变化 {delta['protected_changes']}，"
            f"读取异常 {len(delta['errors'])}，跳过项 {delta['skipped']}。\n\n")
    save(out/"FINAL_REPORT.md",header+summary.read_text(encoding="utf-8-sig"))
    save(out/"changes.json",delta)
    save(out/"manifest.json",info)
    save(out/"workspace_update.json",update)
    save(out/"history.json",dict(events=d["events"],extra=d["extra"]))
    entries={p.name:p for p in out.iterdir()}
    for key in ["TASK_SPEC.md","task_config.json","STATUS.json","PROGRESS.md"]:
        entries[key]=run/key
    for folder in ("decisions","verification"):
        for p in (run/folder).rglob("*"):
            if p.is_file() and p.suffix in (".md",".json",".py"):
                key=p.relative_to(run).as_posix()
                entries[key]=under(run,key)
    if archive:
        pack(out/"HANDOVER.zip","handover",identity,entries)
    return dict(output=str(out),status=status,unverified_changes=changed)


def deliver(run,c,d,manifest,selection,out):
    require(not d["owner"],"运行中禁止打包业务成果")
    m=read(manifest)
    identity=m["identity"]
    require(identity["run_id"]==c["run_id"] and identity["revision"]==d["revision"]
            and identity["plan_sha256"]==d["frozen"]["task_config.json"], "清单与任务不匹配")
    root=root_of(run)
    files={}
    for k in selection:
        require(public(k) and any(within(k,s) for s in c["create"]+c["edit"])
                and k in m["files"], "请从清单中显式选择授权成果")
        p=under(root,k)
        require(digest(p)==m["files"][k]["sha256"], "清单已过期: "+k)
        files[k]=p
    require(files, "选择为空")
    return pack(out,"results",identity,files)


def continuation(run):
    """Read only. Never grant execution, renew a deadline or trust partial output."""
    c,d = load(run)
    child = run/"runtime/child.json"
    require(not d["owner"] and (not child.exists() or read(child)["phase"]=="exited"),
            "先确认全部写者已停止并交回")
    root = root_of(run)
    checked, changed, partial = [], [], []
    for e in d["events"]:
        if e["result"] == "passed" and e["stage"] in d["done"]:
            for key, record in read(under(run,e["evidence"]))["assets"].items():
                path = under(root,key)
                ok = path.is_file() and digest(path) == record["sha256"]
                (checked if ok else changed).append(key)
    pending = [s for s in c["stages"] if s["id"] not in d["done"]]
    for s in pending:
        partial.extend(k for k in s["outputs"] if under(root,k).is_file())
    require(read(run/"runtime/ledger.json")["revision"]==d["revision"], "读取期间状态变化，重新核对")
    return dict(run_id=c["run_id"],revision=d["revision"],done=d["done"],
                blocked=d["blocked"],pending=[s["id"] for s in pending],
                reasons={e["stage"]:e["reason"] for e in d["events"]
                         if e["stage"] in d["blocked"] and e.get("reason")},
                checked=sorted(set(checked)),changed=sorted(set(changed)),
                unverified=partial,create_conflicts=[p for p in c["create"] if under(root,p).exists()],
                recheck_access=[s["id"] for s in pending if s.get("access")!="local" or s.get("attended")],
                note="只读候选。先核实写者、保护范围和断点，再选白天直跑或新编号。旧授权与期限不自动续用。")


def parse():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest="cmd",required=True)
    parser.add_argument("--version",action="version",version="dot-staged-delegation 1.2.1")
    p=cmds.add_parser("recommend",help="只读预览各阶段的推荐档位、理由和选定档位")
    p.add_argument("folder",type=Path)
    p=cmds.add_parser("continuation",help="只读汇总已验收资产、未验收断点和旧路径冲突")
    p.add_argument("run",type=Path)
    p=cmds.add_parser("profile",help="只读扫描指定根目录并生成工作区档案")
    for name in ("root","out"):
        p.add_argument("--"+name,type=Path,required=True)
    for name in ("machine","workspace"):
        p.add_argument("--"+name,required=True)
    for name,val in (("depth",2),("limit",10000)):
        p.add_argument("--"+name,type=int,default=val)
    for name in ("exclude","package"):
        p.add_argument("--"+name,action="append",default=[])
    p.add_argument("--conventions",type=Path)
    p=cmds.add_parser("unpack",help="核对并解压到全新暂存目录，省略 --out 只验证")
    p.add_argument("file",type=Path)
    p.add_argument("--kind",required=True,choices=["profile","task","handover","results"])
    p.add_argument("--out",type=Path)
    p.add_argument("--max-mib",type=int,default=2048)
    for command in ("draft","plan","init"):
        p=cmds.add_parser(command)
        p.add_argument("folder",type=Path)
        if command=="plan":
            p.add_argument("--manual",action="store_true",help="由用户直接启动首批")
            p.add_argument("--target-root")
            p.add_argument("--target-package")
            p.add_argument("--confirmed",action="store_true")
            p.add_argument("--zip",type=Path)
        if command=="init":
            p.add_argument("--root",type=Path,required=True)
            p.add_argument("--paths",type=Path,required=True)
            p.add_argument("--machine",required=True)
            p.add_argument("--workspace",required=True)
            p.add_argument("--management",default="delegation")
            p.add_argument("--approved",action="store_true")
    for command in ("status","publish","claim","beat","verify","issue","recover","extend","handover","deliver","run"):
        p=cmds.add_parser(command)
        p.add_argument("run",type=Path)
        if command in ("claim","recover"):
            p.add_argument("--revision",type=int,required=True)
        if command=="claim":
            p.add_argument("--agent",required=True)
            p.add_argument("--access-checked",action="store_true",help="执行者已核实在场条件与当前授权范围")
        if command in ("beat","verify","issue","extend","run"):
            p.add_argument("--token",required=True)
        if command=="run":
            p.add_argument("--exec",dest="execute",nargs=argparse.REMAINDER,required=True)
        if command=="beat":
            p.add_argument("--progress",default="")
        if command=="verify":
            p.add_argument("--script",required=True)
            p.add_argument("--decision")
            p.add_argument("--timeout",type=int,default=600)
        if command=="issue":
            p.add_argument("--type",choices=["error","quality","blocked","guard"],required=True)
        if command in ("issue","recover"):
            p.add_argument("--reason",required=True)
            p.add_argument("--writers-stopped",action="store_true",required=True)
        if command=="extend":
            p.add_argument("--stage",type=Path,required=True)
            p.add_argument("--decision",required=True)
        if command in ("handover","deliver"):
            p.add_argument("--out",type=Path,required=True)
        if command=="handover":
            p.add_argument("--summary",type=Path,required=True)
            p.add_argument("--zip",action="store_true")
        if command=="deliver":
            p.add_argument("--manifest",type=Path,required=True)
            p.add_argument("--selection",type=Path,required=True)
    return parser.parse_args()


def main(a):
    cmd=a.cmd
    if cmd=="profile":
        return profile(a.root,a.out,a.machine,a.workspace,a.depth,a.limit,a.exclude,a.package,a.conventions)
    if cmd=="unpack":
        m=inspect_zip(a.file,a.kind,a.out,a.max_mib)
        return dict(identity=m["identity"],files=len(m["files"]),kind=m["kind"])
    if cmd=="draft":
        a.folder.mkdir(parents=True,exist_ok=False)
        for name in ("TASK_SPEC.md","task_config.json","confirmation.md","paths.json"):
            shutil.copyfile(TEMPLATES/name,a.folder/name)
        return str(a.folder)
    if cmd=="recommend":
        return tier_preview(read(a.folder/"task_config.json"))
    if cmd=="plan":
        return prepare(a.folder,a.confirmed,a.zip,a.target_root,a.target_package,a.manual)
    if cmd=="continuation":
        return continuation(a.run.resolve(strict=True))
    if cmd=="init":
        require(a.approved, "核对计划并获得启动授权后再初始化")
        c=validate(read(a.folder/"task_config.json"))
        run=under(a.root,a.management+"/runs/"+c["run_id"])
        require(not run.exists(), "本轮已存在，请检查原状态，不得重复初始化")
        init_run(a.folder,a.root,run,read(a.paths),a.machine,a.workspace)
        return str(run)
    run=a.run.resolve(strict=True)
    if cmd=="run":
        return run_child(run,a.token,a.execute)
    if cmd=="status":
        c,d=load(run)
        info=read(run/"STATUS.json")
        require(info["revision"]==d["revision"] and info["action"]==d["action"],"状态未同步，检查后 publish")
        if d["owner"]:
            info["owner"]={k:v for k,v in d["owner"].items() if k!="token"}
        if (run/"runtime/child.json").exists():
            info["last_child"]=read(run/"runtime/child.json")
        return info
    exclusive=cmd in ("claim","recover","issue","verify","handover","deliver")
    with (mutex(run,"writer") if exclusive else nullcontext()), mutex(run):
        c,d=load(run)
        child=run/"runtime/child.json"
        if exclusive and cmd!="recover" and child.exists():
            require(read(child)["phase"]!="running", "上次计算退出状态未知，请先核实旧进程")
        if cmd=="publish":
            return commit(run,c,d,"",False)
        if cmd=="claim":
            return claim(run,c,d,a.revision,a.agent,a.access_checked)
        if cmd=="recover":
            require(d["owner"] and d["revision"]==a.revision and a.reason.strip(), "检查持有者与版本")
            if child.exists() and read(child)["phase"]=="running":
                previous=read(child)
                try:
                    if os.name=="nt":
                        import ctypes
                        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
                        kernel.OpenProcess.restype=ctypes.c_void_p
                        handle=kernel.OpenProcess(0x100000,False,previous["pid"])
                        if handle:
                            kernel.CloseHandle(ctypes.c_void_p(handle))
                            raise ValueError("旧进程仍可见，不允许接管")
                        require(ctypes.get_last_error()==87,"无法确认旧进程退出")
                    else:
                        os.kill(previous["pid"],0)
                        raise ValueError("旧进程仍可见，不允许接管")
                except ProcessLookupError:
                    pass
                save(child,dict(previous,phase="stopped_confirmed",at=now()))
            return settle(run,c,d,"interrupted",a.reason)
        if cmd=="handover":
            return handover(run,c,d,a.out,a.summary,a.zip)
        if cmd=="deliver":
            return deliver(run,c,d,a.manifest,read(a.selection),a.out)
        owned(d,a.token)
        if cmd=="beat":
            return commit(run,c,d,a.progress,False)
        if cmd=="extend":
            return append_stage(run,c,d,read(a.stage),a.decision)
        if cmd=="issue":
            return settle(run,c,d,a.type,a.reason,global_stop=a.type=="guard")
        if cmd=="verify":
            return verify(run,c,d,a.script,a.decision,a.timeout)
    raise ValueError("未知操作")


if __name__=="__main__":
    try:
        print(json.dumps(main(parse()), ensure_ascii=False, indent=2))
    except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile,subprocess.SubprocessError) as exc:
        sys.exit("停止并核查: "+str(exc))
