import threading
import sys
from importlib.util import find_spec
import tempfile
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit
from . import PACKAGES
from .theme import FONT, colors as c, THEMES, DENSITIES, SPACING, DEFAULTS
from .widgets import row, button, label
from .document import Problem
from .jobs import Job, invoke
from .devices import drivers, nvidia
from .model import (CAT, CUSTOM, MODELS, COMPONENTS, MODEL, HOME, ORT, available, change, defaults,
                    locations, settings, sizes, title, compatible, stamp, identify, remove, component)
from .assets import package_keys, storage


def clickable_row(box, action):
    for widget in (box, box.winfo_children()[0]):
        widget.configure(cursor="hand2")
        widget.bind("<Button-1>", action)


def open_on_row(box, field):
    def open_list(event):
        field.focus_set()
        field.event_generate("<Down>")
    clickable_row(box, open_list)


def select(parent,prompt,options,initial=None):
    box=row(parent,pady=4)
    label(box,prompt,10,c.MUTED,width=13).pack(side="left")
    field=ttk.Combobox(box,state="readonly",values=list(options.values()))
    field.pack(side="left",fill="x",expand=True,ipady=3)
    keys=list(options)
    field.current(keys.index(initial) if initial in keys else 0)
    field.value=lambda:keys[field.current()]
    open_on_row(box, field)
    return field


def devices():
    cards={"auto":"自动选择 · 仅启用本机已验证收益的 GPU","cpu":"仅 CPU"}
    for d in settings().get("cards",[]):
        cards[d["id"]]=d["name"]+"  /  "+d["id"].split(":")[0].upper()+"  ·  "+d["id"][-6:]
    return cards


def details(m):
    if not m:return "尚无实际推理记录"
    def mb(k):
        return f'{m[k]/1e6:.0f} MB' if k in m else "待确认"
    return (f'{title(m["model"])}  ·  {m["version"]}\n{m["actual"]}\n'
            f'加载 {m["load"]} 秒，识别 {median(m["times"][1:] or m["times"]):.3f} 秒，音频 {m["duration"]:.2f} 秒\n'
            f'进程峰值 {mb("rss")}，独立显存 {mb("dedicated")}，共享 {mb("shared")}')


def picks(body,cfg):
    pref=select(body,"转写偏好",{"auto":"自动推荐","quality":"质量优先 · 评估 1.7B","speed":"速度优先 · 评估 0.6B"},cfg["preference"])
    model=select(body,"指定模型",{k:title(k) for k in ("auto",*MODELS)},cfg["model"])
    dev=select(body,"设备",devices(),cfg["device"])
    def read():
        if model.value()!="auto" and not compatible(model.value(),dev.value()):
            messagebox.showerror("设置不兼容","请改用兼容设备或模型。",parent=body)
            return
        cfg.update(model=model.value(),device=dev.value(),preference=pref.value())
        return cfg
    return read,model


def options(app,job=None,new=False):
    w=app.show_page("另存新版本" if new else "本项设置" if job else "本批设置")
    body=tk.Frame(w,bg=c.PAPER,padx=18,pady=13)
    body.pack(fill="both",expand=True,padx=14,pady=12)
    cfg=dict(job.config if job else app.batch_config)
    label(body,"仅影响这条视频" if job else "仅影响下一次提交",13,c.INK,True).pack(anchor="w",pady=6)
    method=select(body,"提取方式",{False:"自动选择",True:"强制重新转写 · 获取独立音频"},True if new else job.force if job else app.force.get())
    lang=select(body,"原声字幕语言",{"":"自动判断","zh":"中文","en":"英语","ja":"日语","ko":"韩语","yue":"粤语"},job.language if job else app.current_lang())
    read,model=picks(body,cfg)
    track=None
    if job and job.options:
        kind=next(iter(job.options))
        track=select(body,"音轨" if kind=="audio" else "字幕轨",{"":"重新判断",**{i:i for i in job.options[kind]}})
    bar=row(body,pady=6)
    label(bar,"术语提示",10,c.MUTED,width=13).pack(side="left")
    terms=ttk.Entry(bar)
    terms.pack(side="left",fill="x",expand=True)
    clickable_row(bar, lambda e: terms.focus_set())
    terms.insert(0,cfg.get("terms",""))
    def state(e=None):
        terms.configure(state="disabled" if model.value()=="sense" else "normal")
    model.bind("<<ComboboxSelected>>",state)
    state()
    label(body,"仅提示本次识别。逗号分隔，最多 72 个 UTF-8 字节，可能引入误识。\n字幕语言不限制语音识别。SenseVoice 不支持术语。",9,c.MUTED,justify="left").pack(fill="x")
    def apply():
        if not read():return
        words="" if model.value()=="sense" else terms.get().strip().replace("，",",")
        if len(words.encode())>72 or "<|" in words:
            messagebox.showerror("术语有误","请缩短术语并移除控制符。",parent=w)
            return
        cfg.update(terms=words,subtitle="",audio="")
        if track and track.value():cfg[kind]=track.value()
        if job:
            app.override(job,cfg,method.value(),lang.value(),new)
        else:
            app.batch_config=cfg
            app.batch_custom=True
            app.force.set(method.value())
            app.lang.set(lang.get())
            app.inspect()
        app.back()
    button(body,"另存新版本" if new else "应用本项并排队" if job else "应用到本批",apply,True).pack(anchor="e",pady=12)


def request_install(app,key,keys,link=None,migrate=None,device="cpu"):
    if app.install_id:
        app.select(app.install_id)
        return
    cfg=defaults()
    waiting=[j for j in app.jobs.values() if j.stage=="需要模型" and key in MODELS and
             j.config["model"] in ("auto",key) and compatible(key,j.config["device"],j.config.get("terms"))
             and (component(key,j.config["device"]) in ("",*keys) or available(component(key,j.config["device"]),locations()))]
    summary=[]
    for k in keys:
        size,used,peak=sizes(k)
        hosts="、".join(sorted({urlsplit(f["url"]).hostname for f in CAT[k]["files"]}))
        summary.append(f"{title(k)}  ·  {CAT[k]['version']}\n{hosts}    下载 {0 if migrate else size/1e6:.1f} MB，安装 {used/1e6:.0f} MB，峰值 {peak/1e9:.2f} GB\n{storage(k,cfg)}")
    if link:summary.append(f"只读关联你信任的模型目录，不删除原文件。\n{link}")
    if waiting:
        summary.append("安装通过后继续以下任务，已取消的除外\n"+"、".join(f"#{j.uid} {j.title[:12]}" for j in waiting[:10])+f"  共 {len(waiting)} 项")
    summary.append("取消安装不影响字幕任务。仅在本机使用自建语音自检。")
    if not messagebox.askokcancel("确认安装或自检   ·   "+title(key),"\n\n".join(summary),parent=app.root):return
    cfg.update(asset=key,keys=keys,link=link,migrate=migrate,check_device=device,resume=[j.token for j in waiting])
    app.background(cfg,"安装与自检 · "+title(key))


def trial_result(app,j):
    w=app.show_page("短样对比")
    label(w,"同一段音频  ·  不写入文稿",13,c.INK,True).pack(anchor="w",padx=16,pady=12)
    if not j.config.get("clip"):
        label(w,"参考稿　陈老师用 Python 调用 API，传入十五个参数，不是五十个。",10,c.MUTED).pack(anchor="w",padx=16)
    boxes=row(w,padx=12,pady=10)
    cards=[]
    for i,(text,m) in enumerate(j.trial):
        area=tk.Text(boxes,width=1,height=11,bg=c.PAPER,fg=c.INK,wrap="char",font=(FONT,10),padx=12,pady=10,bd=0)
        area.pack(side="left",expand=True,fill="both",padx=4)
        area.insert("end",text)
        area.config(state="disabled")
        cards.append(area)
    bar=row(w,padx=12)
    def reveal(choice):
        for btn in bar.winfo_children():btn.destroy()
        for i,(_,m) in enumerate(j.trial):
            cards[i].config(state="normal")
            cards[i].insert("end","\n\n"+details(m))
            cards[i].config(state="disabled")
            def save(metric=m):
                change(defaults=dict(defaults(),model=metric["model"],device=metric["device"]))
                if not app.batch_custom:
                    app.batch_config=defaults()
                app.back()
            button(bar,f"将第 {i+1} 项设为默认",save,small=True).pack(side="left",padx=4)
        if j.config.get("benchmark"):
            choice=f"稳定耗时比 CPU / GPU = {j.trial[-1][1]['ratio']}。仅在计算可确认、结果一致且有收益时自动选择。"
        label(w,choice,9,c.TEAL).pack(anchor="w",padx=18,pady=10)
    if len(cards)==1 or j.config.get("benchmark"):reveal("自检完成")
    else:
        for x in ("左侧更准","相当","右侧更准","难判断"):
            button(bar,x,lambda x=x:reveal(x)).pack(side="left",padx=4)

def display_settings(app, body):
    ui = app.appearance
    values = {}
    def apply(**updates):
        try:
            ui.update(**updates)
            error.config(text="")
        except OSError:
            error.config(text="设置未保存，请检查配置目录权限。")
        sync()

    def sync(event=None):
        for key, var in values.items():
            var.set(ui.prefs[key])

    def choices(key, name, items):
        line = row(body, pady=9)
        label(line, name, 10, c.INK, True).pack(side="left")
        values[key] = tk.StringVar(body)
        buttons = {}
        for item in reversed(items):
            control = tk.Radiobutton(line, text=str(item), variable=values[key], value=item,
                           command=lambda k=key, v=item: apply(**{k:v}), indicatoron=False,
                           selectcolor=c.TINT, bg=c.FIELD, activebackground=c.TINT,
                           fg=c.INK, activeforeground=c.TEAL, bd=0, padx=12, pady=7,
                           relief="flat", cursor="hand2")
            control.pack(side="right", padx=2)
            buttons[item] = control
        sequence = list(items)
        def advance(event):
            current = sequence.index(values[key].get())
            buttons[sequence[(current + 1) % len(sequence)]].invoke()
        clickable_row(line, advance)

    choices("theme", "应用主题", THEMES)
    choices("density", "队列密度", DENSITIES)
    choices("spacing", "阅读行距", SPACING)
    values["size"] = tk.IntVar(body)
    line = row(body, pady=8)
    label(line, "阅读字号", 10, c.INK, True).pack(side="left")
    size = ttk.Combobox(line, width=5, state="readonly", textvariable=values["size"],
                        values=list(range(9, 24)))
    size.pack(side="right")
    open_on_row(line, size)
    size.bind("<<ComboboxSelected>>", lambda e: apply(size=values["size"].get()))
    for key, name in (("remember","记住窗口大小和最大化状态"), ("fold","提交后收起输入区")):
        var = values[key] = tk.BooleanVar(body)
        tk.Checkbutton(body, text=name, variable=var, anchor="w", bg=c.PAPER, fg=c.INK,
                       activebackground=c.FIELD, activeforeground=c.INK, selectcolor=c.PAPER,
                       cursor="hand2", pady=7, command=lambda k=key: apply(**{k:values[k].get()})).pack(fill="x")
    actions = row(body, pady=10)
    button(actions, "恢复本页默认值", lambda: apply(**DEFAULTS), small=True).pack(side="right")
    error = label(actions, "", 9, c.WARN)
    error.pack(side="left")
    body.sync = sync
    body.bind("<Map>", sync)
    sync()


def center(app, tab="常规与外观"):
    win = app.show_page("设置")
    nav = tk.Frame(win, bg=c.BG)
    nav.pack(side="left", fill="y", padx=(16, 10), pady=6)
    content = tk.Frame(win, bg=c.PAPER, highlightthickness=1, highlightbackground=c.EDGE)
    content.pack(fill="both", expand=True, padx=(0, 18), pady=(0, 16))
    sections = ("常规与外观", "采集与转写", "模型与组件", "存储位置", "设备诊断", "对比一小段", "关于与帮助")
    pages = {}
    active = tk.StringVar(win, value=tab)

    def switch():
        for frame in pages.values():
            frame.pack_forget()
        pages[active.get()].pack(fill="both", expand=True)
        general.sync()

    for name in sections:
        tk.Radiobutton(nav, text=name, value=name, variable=active, command=switch,
                       width=12, anchor="w", indicatoron=False, bg=c.BG, fg=c.INK,
                       selectcolor=c.TINT, activebackground=c.SOFT, activeforeground=c.TEAL,
                       relief="flat", bd=0, cursor="hand2", padx=12, pady=10).pack(fill="x", pady=1)
        page = pages[name] = tk.Frame(content, bg=c.PAPER, padx=18, pady=14)
        label(page, name, 13, c.INK, True).pack(anchor="w", pady=(0,12))
    general, capture, main, store, diag, trial, about = pages.values()
    display_settings(app, general)
    switch()
    label(about, "VideoScribe  2.0 RC1    /    Windows x64", 11, c.INK, True).pack(anchor="w",pady=8)
    label(about, "优先使用原声字幕，语音识别在本机完成。队列仅保留在本次会话。", 9,
          c.MUTED, wraplength=450, justify="left").pack(anchor="w",pady=(0,14))
    for name, keys in (("聚焦输入","Ctrl + L"), ("提交","Ctrl + Enter"), ("打开旧稿","Ctrl + O"),
                       ("设置","Ctrl + ,"), ("返回","Esc"), ("查找文稿","Ctrl + F")):
        line = row(about, pady=6)
        label(line,name).pack(side="left")
        label(line,keys,10,c.MUTED).pack(side="right")
    cfg = defaults()
    read, _ = picks(capture, cfg)

    def save_defaults():
        if not read():
            return
        # 其他设置页可能已经更改存储位置，不把打开页面时的旧值写回。
        values = {key: cfg[key] for key in ("model", "device", "preference")}
        try:
            change(defaults=dict(defaults(), **values))
        except OSError:
            feedback.config(text="保存失败，请检查配置目录权限。", fg=c.WARN)
            return
        if not app.batch_custom:
            app.batch_config.update(values)
        feedback.config(text="已保存，仅影响新任务。", fg=c.MUTED)

    label(capture, "默认优先使用环境变量指定的模型。" if CUSTOM else "仅在需要语音识别时使用。可用显卡请在设备诊断中检测。",
          9, c.MUTED, wraplength=450, justify="left").pack(anchor="w",pady=12)
    bar=row(capture,pady=6)
    button(bar,"保存默认设置",save_defaults,True,small=True).pack(side="right")
    feedback=label(bar,"",9,c.MUTED)
    feedback.pack(side="left")
    field=row(main)
    table=ttk.Treeview(field,columns=("type","name","status"),show="headings",height=4,selectmode="browse")
    for k,n,b in (("type","分类",68),("name","模型与独立运行组件",240),("status","状态",158)):
        table.column(k,width=b,minwidth=45)
        table.heading(k,text=n,anchor="w")
    scroll=ttk.Scrollbar(field,command=table.yview)
    scroll.pack(side="right",fill="y")
    table.configure(yscrollcommand=scroll.set)
    table.pack(fill="x",pady=5)
    detail=label(main,"",9,c.MUTED,justify="left")
    detail.pack(fill="x")
    detail.bind("<Configure>", lambda e: detail.config(wraplength=max(220, e.width-6)))
    actions=row(main,pady=5)
    def refresh():
        paths=locations()
        selected=table.selection()
        rows=sorted((*MODELS,*COMPONENTS),key=lambda k:(k in COMPONENTS,not available(k,paths)))
        table.delete(*table.get_children())
        checks=settings().get("checks",{})
        for k in rows:
            status="可安装" if k!="sense" else "可关联"
            if k in paths:
                if not available(k,paths):status="文件不完整"
                elif checks.get(k,{}).get("stamp")==stamp(k,paths):status="已安装 · 自检通过"
                else:status="已有文件 · 待自检"
            table.insert("","end",iid=k,values=("组件" if k in COMPONENTS else "模型",title(k),status))
        table.selection_set(selected[0] if selected else rows[0])
        app.inspect()
    def action(k,op):
        paths=locations()
        loc=paths.get(k)
        if CUSTOM and identify(Path(CUSTOM))==k and op!="check":
            messagebox.showinfo("外部指定","当前由 VIDEOSCRIBE_MODEL 指定，请先解除环境变量后重启。",parent=win)
            return
        if op=="remove":
            if app.install_id or any(not j.done or j.stage=="需要模型" for j in app.jobs.values()):
                messagebox.showinfo("资源使用中","请先处理或取消仍在等待的任务。",parent=win)
                return
            owned=loc in settings().get("managed",{})
            if messagebox.askyesno("移除资源",("卸载已管理的文件" if owned else "仅解除关联，不删除文件")+f"？依赖此资源的转写将不可用。\n{loc}",parent=win):
                remove(k,loc)
                refresh()
            return
        if op=="associate":
            loc=filedialog.askdirectory(parent=win,title="只读关联可信模型目录")
            if not loc:return
            if identify(Path(loc))!=k:raise Problem("目录内容与当前所选模型不符。")
        if op=="rollback":loc=settings()["previous"][k]
        if op=="migrate":request_install(app,k,[k],migrate=loc)
        elif op in ("associate","rollback"):
            dep=component(k,"cpu")
            request_install(app,k,[dep] if dep and not available(dep,paths) else [],link=loc)
        else:request_install(app,k,package_keys(k,"cpu",paths))
        if app.install_id:app.back()
    def picked(e=None):
        if not table.selection():return
        k=table.selection()[0]
        spec=CAT[k]
        size,use,peak=sizes(k)
        loc=locations().get(k)
        usage="轻量候选" if k=="q06" else "质量候选" if k in ("g17","q17") else "跨显卡候选" if k=="g06" else "自备模型" if k=="sense" else "独立组件"
        detail.config(text=f"{usage}  ·  {spec['version']}  ·  {' / '.join(spec['devices'])}   {spec['license']}\n"+
                      (f"下载 {size/1e6:.1f} MB  ·  安装 {use/1e6:.0f} MB  ·  峰值 {peak/1e9:.2f} GB" if size else "大小由本地文件决定")+
                      "\n"+str(loc or storage(k,defaults())))
        for child in actions.winfo_children():child.destroy()
        def do(op):
            try:action(k,op)
            except (Problem,OSError) as err:messagebox.showerror("无法完成",str(err),parent=win)
        items=[]
        if loc or k!="sense":items.append(("自检" if available(k,locations()) else "安装","check"))
        if k in MODELS:items.append(("关联模型","associate"))
        owned=loc in settings().get("managed",{})
        if loc and loc!=str(MODEL) and settings().get("paths",{}).get(k)==loc:
            items.append(("卸载" if owned else "解除关联","remove"))
        if owned:items.append(("迁移","migrate"))
        if k in settings().get("previous",{}):items.append(("回滚","rollback"))
        for n,op in items:
            button(actions,n,lambda op=op:do(op),primary=op=="check",small=True).pack(side="left",padx=2)
        def more():
            main.pack_forget()
            view = tk.Frame(content, bg=c.PAPER, padx=15, pady=15)
            view.pack(fill="both", expand=True)
            pages["模型与组件"] = view
            def leave():
                view.destroy()
                pages["模型与组件"] = main
                switch()
            button(view, "←  模型与组件", leave, small=True).pack(anchor="w")
            t=tk.Text(view, wrap="char", width=1, bg=c.FIELD, fg=c.INK, bd=0,
                      font=(FONT,10),padx=14,pady=12)
            t.pack(fill="both",expand=True,pady=8)
            t.insert("end",str(loc or storage(k,defaults()))+"\n\n")
            for f in spec["files"]:
                t.insert("end",f["url"]+"\nSHA-256  "+f["sha"]+"\n\n")
            t.config(state="disabled")
        button(actions,"来源与校验",more,flat=True,small=True).pack(side="right")
    table.bind("<<TreeviewSelect>>",picked)
    refresh()
    for k,name in [("archive","归档目录"),("storage","模型目录"),("components","组件目录"),("temp","任务临时目录")]:
        b=row(store,pady=5)
        label(b,name,10,c.INK,True).pack(side="left")
        loc=label(store,str(app.folder if k=="archive" else cfg[k]),9,c.MUTED,wraplength=570,justify="left")
        loc.pack(fill="x",pady=(0,12))
        loc.bind("<Configure>",lambda e: e.widget.config(wraplength=max(180,e.width-6)))
        def choose(k=k,loc=loc):
            if k=="archive":
                app.choose()
                loc.config(text=str(app.folder))
                return
            selected=filedialog.askdirectory(parent=win)
            if selected:
                path=str(Path(selected).resolve())
                try:
                    with tempfile.TemporaryFile(dir=path):pass
                    change(defaults=dict(defaults(),**{k:path}))
                    app.batch_config[k]=path
                    loc.config(text=path)
                except OSError:messagebox.showerror("无法写入","请选择可写目录。",parent=win)
        button(b,"更改",choose,small=True).pack(side="right")
        for target in (b, b.winfo_children()[0], loc):
            target.config(cursor="hand2")
            target.bind("<Button-1>", lambda e, op=choose: op())
    label(store,"改目录仅影响后续任务。迁移后旧副本保留，回滚前会重新自检。",9,c.MUTED).pack(fill="x")
    diagnostics(app,diag,win)
    comparison(app,trial,win)


def runtime_status():
    # 只查询安装状态，不在窗口进程中加载模型或原生推理库。
    missing = [name for module,name in PACKAGES.items() if find_spec(module) is None]
    if not (Path(sys.prefix)/"Lib/site-packages/nodejs_wheel/node.exe").is_file():
        missing.append("内置 Node.js")
    version = sys.version.split()[0]
    status = "未找到 " + "、".join(missing) if missing else "已发现基础组件"
    return f"Python {version}  ·  {status}"


def diagnostics(app,parent,w):
    top=row(parent)
    log=tk.Text(parent,height=13,width=1,wrap="char",font=(FONT,10),bg=c.BG,fg=c.INK,bd=0,padx=12,pady=10)
    log.pack(fill="both",expand=True,pady=10)
    def show(msg):
        log.config(state="normal")
        log.delete("1.0","end")
        log.insert("end",runtime_status()+"\n\n"+msg)
        log.config(state="disabled")
    def probe():
        btn.config(state="disabled")
        show("正在独立进程中检测运行组件，不加载语音模型…")
        result=[]
        def work():
            try:
                cards=nvidia()
                paths=locations()
                lines=["设备与驱动"]+[f"{n}  {v}" for n,v in drivers()]
                for k in COMPONENTS:
                    if not available(k,paths):
                        lines.append(title(k)+" 未装或不完整")
                        continue
                    try:
                        data=invoke(dict(mode="runtime" if k==ORT else "probe",runtime=paths[k],work=str(HOME)),
                                    Job(0,"",HOME,{}),lambda e:None)
                        cards.extend(data.get("cards",[]))
                        lines.append(title(k)+" 已加载")
                    except Problem as e:lines.append(title(k)+" "+str(e))
                cards=list({i["id"]:i for i in cards}.values())
                lines+=["\n可选设备"]+[d["name"]+" "+d["id"].split(":")[0]+f"  可用 {d['free']/1e9:.2f} GB"+
                        ("（共享）" if d["shared"] else "") for d in cards]
                change(cards=cards)
                result.append("\n".join(lines)+"\n重新打开设置以更新设备列表。\n"+recent())
            except Exception:result.append("检测失败，CPU 与字幕仍可使用。")
        def poll():
            if not result:w.after(180,poll)
            else:
                show(result[0])
                btn.config(state="normal")
        threading.Thread(target=work,daemon=True).start()
        poll()
    def recent():
        data=settings()
        return "\n最近一次实际推理\n"+details(data.get("last"))+"\n"+data.get("fallback","")+"\n\n加速对照\n"+(
            "\n".join(title(k)+f"  CPU / GPU = {v['ratio']}，"+("通过" if v["accelerated"] else "未启用")
                      for k,v in data.get("bench",{}).items()) or "尚未对照")
    btn=button(top,"重新检测设备与组件",probe,True)
    btn.pack(side="left")
    show("先检测硬件和组件，再用「对比一小段」检查真实推理与加速收益。\n"+recent())


def comparison(app,parent,w):
    models={k:title(k) for k in MODELS if available(k,locations())}
    if not models:
        label(parent,"请在「模型与组件」中安装或关联模型。",11,c.MUTED).pack(anchor="w")
        return
    first=select(parent,"第一项",models)
    second=select(parent,"第二项",{"":"只做单模型自检",**models})
    dev=select(parent,"运行设备",{k:v for k,v in devices().items() if k!="auto"})
    clips={"":"内置中英短样"}
    clips.update({j.uid:j.title for j in app.jobs.values() if j.identity and not j.install})
    clip=select(parent,"样本",clips)
    def start(bench=False):
        d=dev.value()
        if bench and (d=="cpu" or clip.value()):
            messagebox.showinfo("设备对照","请选择 GPU 与内置短样。",parent=w)
            return
        pairs=[(first.value(),"cpu"),(first.value(),d)] if bench else [(k,d) for k in (first.value(),second.value()) if k]
        if any(not compatible(k,dev) or package_keys(k,dev,locations()) for k,dev in pairs):
            messagebox.showinfo("缺少组件","请选兼容模型并安装该设备需要的运行组件。",parent=w)
            return
        cfg=dict(defaults(),compare=pairs,benchmark=bench)
        if clip.value():
            j=app.jobs.get(clip.value())
            if not j or not messagebox.askokcancel("试用前确认","会获取整条独立音轨，只识别开头最多 10 秒，结束后清理。",parent=w):return
            cfg["clip"]=dict(url=j.url,identity=j.identity,audio=j.config["audio"])
        app.background(cfg,"短样对照" if bench else "识别试用")
        app.back()
    label(parent,"模型对比先盲选再揭示结果。设备对照会运行同一模型，按三次稳定耗时的中位数比较。\n只有计算已确认、输出一致且有收益的组合可用于自动加速。",9,c.MUTED,justify="left",wraplength=570).pack(anchor="w",pady=10)
    button(parent,"开始试用",start,True).pack(anchor="w",pady=8)
    button(parent,"对照 CPU 与指定 GPU",lambda:start(True)).pack(anchor="w")
