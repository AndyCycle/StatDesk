"""Compile a confirmed plan to a SAS program and read its validated reporting tables."""
from datetime import datetime, timezone
import math
import re

from . import DeskError, VERSION
from .agent import TOOLS
from .plan import validate, Plan, SAP_FIELDS, OUTPUTS
from .sas_engine import execute, literal, read_rows, template

COMPARE = {"welch","ancova","binary","survival"}
FIGURES = {"ancova":"调整均值差","welch":"均值差","binary":"风险差（比例）",
           "survival":"Kaplan–Meier 曲线","mmrm":"各访视调整均值"}
TABLES = {
    "mmrm":[("mm_population","纳入模型的受试者和观测",["组别","筛选后人数","模型人数","未纳入人数","模型观测数"]),
            ("mm_lsmeans","各访视调整均值",["访视","组别","观测 n","LS Mean","SE","95% CI 下限","95% CI 上限"]),
            ("mm_contrasts","各访视组间差",["访视","调整均值差","SE","df","95% CI 下限","95% CI 上限","双侧 P"])],
    "qc": [("structural","结构质控",["检查项","数量"]),("completeness","字段完整性",
            ["字段","类型","不同值","缺失数","缺失率"])],
    "baseline":[("baseline","基线特征",["变量","统计量 / 分类水平","治疗组","组内 N","结果"])],
    "welch":[("observed","观察值",["组别","n","均值","SD","中位数"])],
    "ancova":[("observed","观察值",["组别","n","均值","SD","中位数"]),
              ("adjusted","调整后均值",["组别","n","LS Mean","SE"])],
    "binary":[("rates","应答比例",["组别","n","事件 n (%)","Wilson 95% CI (%)"]),
              ("comparison_result","风险差（百分点）",["风险差","95% CI 下限","95% CI 上限","Fisher 双侧 P"])],
    "survival":[("survsummary","Kaplan–Meier 估计",["组别","n","事件","删失","中位时间","95% CI 下限","95% CI 上限"]),
                ("lr","生存分布比较",["检验","χ²","df","双侧 P"])],
    "ae":[("safety","治疗期间出现的不良事件",["SOC","PT","治疗组","安全集 N","发生人数 n (%)","事件次数"])],
    "size":[("target","两独立组均值差 · 1:1 优效性设计",
             ["预期差值","共同 SD","双侧 α","目标把握度","脱落率","每组可分析","总入组"])],
    "sap":[("draft","统计分析计划草稿",["章节","已填写内容"])],
}


def specs(plan):
    tabs=TABLES[plan.tool].copy()
    if plan.tool in {"welch","ancova"}:
        label = "调整均值差" if plan.tool=="ancova" else "均值差"
        tabs.append(("comparison_result",label,["估计","SE","df","t","95% CI 下限","95% CI 上限","双侧 P"]))
    if plan.tool in COMPARE:
        tabs.insert(0,("disposition","受试者纳入情况",["组别","分析集 N","缺失排除","纳入分析 n"]))
    return tabs


def filters(plan):
    return {**plan.where, **({plan.flag:plan.flag_value} if plan.flag else {})}


def notes(plan):
    k = plan.tool
    info = []
    if k not in ("sap","size"):
        where = "，".join(f"{c}={v}" for c,v in filters(plan).items()) or "全部记录"
        info.append(f"分析范围为 {where}。组别变量为 {plan.group or '未指定'}。")
    if k in COMPARE:
        info.append(f"终点变量为 {plan.value}"+(f"（{plan.unit}）" if plan.unit else "")+"。按完整病例分析，缺失不插补。")
        if k!="survival":
            info.append(f"比较方向为另一组减去对照组（{plan.control}）。双侧检验，未调整多重性。")
    info+={
        "mmrm":[f"主要比较访视为 {plan.target_visit}。连续终点 {plan.value}（{plan.unit or '单位未指定'}）。另一组减去对照组（{plan.control}）。",
                f"PROC MIXED，固定效应为治疗组、访视 {plan.visit}、组别与访视交互、基线 {plan.base} 及基线与访视交互。",
                "REML 拟合，以受试者为重复测量单位，组内协方差为非结构化矩阵（UN），自由度采用 Kenward–Roger 方法。",
                "假设给定模型协变量和已观测结果后为随机缺失（MAR），使用选定访视有完整协变量和结局的记录，不做单值插补。各访视 P 值均为双侧，未做多重性校正。"],
        "qc":["唯一键为 "+(" + ".join(plan.keys or [plan.subject]) or "未指定")+"。键不全单列，重复键按多余行计数。",
              "空白及单个英文句点视为缺失。质控仅覆盖列出的结构规则。"],
        "baseline":["连续变量按非缺失例计，SD 为样本标准差，分位数采用 SAS PCTLDEF=5。分类变量分母含缺失，缺失单列。NE 为不可估。"],
        "welch":["SAS PROC TTEST，采用 Satterthwaite 自由度与不等方差双侧 t 检验。"],
        "ancova":[f"SAS PROC GLM，治疗组作为分类变量，校正连续基线 {plan.base}。采用共同斜率和同方差模型，报告 LS Mean 与调整均值差。"],
        "binary":[f"事件为 {plan.event}，非事件为 {plan.other}。Wilson 组内区间，Newcombe 风险差区间，双侧 Fisher 精确检验。"],
        "survival":[f"{plan.censor}={plan.event} 表示事件，{plan.censor}={plan.other} 表示右删失。单位为 {plan.unit}。",
                    "SAS PROC LIFETEST，未分层双侧 log-rank。中位时间和 95% CI 取 Quartiles 表，采用 log-log 变换。NE 表示未达到或无法估计。"],
        "ae":[f"按受试者表的 {plan.subject} 与事件表的 {plan.ae_subject} 关联，计入 {plan.teae}={plan.teae_value} 的记录。",
              "分母为受试者表中筛选后的组内人数，包含无事件者。任何事件、每个 SOC 及 SOC 内的每个 PT 均按受试者去重。",
              "并排显示的治疗组列采用 n (%) [E]，n 为发生人数，E 为事件次数。"],
        "size":["SAS PROC POWER，双侧等方差两独立样本 t 检验。每组可分析人数除以（1 − 脱落率）后向上取整。未考虑期中分析、多重性或聚类。"],
        "sap":["统计分析计划供项目组讨论。待确认章节需要补全，提交前核对方案和版本。"]
    }[k]
    return info


def string(text):
    """Non-executable display strings. SAS does not resolve macros inside single quotes."""
    text = re.sub(r"[\x00-\x1f]", " ", text)
    return "'"+text.replace("'","''")+"'"


def variables(plan, maps):
    k=plan.tool
    params={"tool":k}
    if k=="size":
        params.update({key:format(getattr(plan,key),".15g") for key in ("alpha","power","delta","sd","dropout")})
    elif k!="sap":
        col=maps[0]
        params["filter"]=" and ".join(f"({col[key]}={literal(v)})" for key,v in filters(plan).items()) or "1"
        if plan.subject:
            params["subject"]=col[plan.subject]
        if plan.group:
            params["arm"]=col[plan.group]
        if k in COMPARE or k=="mmrm":
            params.update(ref=literal(plan.control),outcome=col[plan.value])
        if k in {"ancova","mmrm"}:
            params.update(covar=col[plan.base])
        if k=="mmrm":
            params.update(visit=col[plan.visit],nvis=len(plan.visits),target=plan.visits.index(plan.target_visit)+1)
        if k in ("survival","binary"):
            params.update(indicator=col[plan.censor if k=="survival" else plan.value],
                          event_value=literal(plan.event),non_event=literal(plan.other))
        if k=="survival":
            params["nticks"]=len(plan.risk_times)
            params["ticks"]=" ".join(format(t,".15g") for t in plan.risk_times)
        if k=="ae":
            params.update({key:maps[1][getattr(plan,key)] for key in ("ae_subject","soc","term","teae")})
            params["teae_value"]=literal(plan.teae_value)
    return "\n".join(f"%let {key}={v};" for key,v in params.items())


def reports(plan, context):
    code, oid = context["code"], plan.output_id or OUTPUTS[plan.tool]
    label = "模拟数据" if context["demo"] else "内部草稿"
    title = plan.title or TOOLS[plan.tool]
    sub = f"{plan.population or '见分析范围'} | {plan.source or '探索性草稿'} | 数据截止 {plan.cutoff or '未指定'}"
    output = ["ods html file='tfl.html' style=journal encoding='utf-8';",
              f"title1 j=l {string(code+' | '+oid)} j=r {string(label+' / SAS 输出快照')};",
              f"title2 {string(title)};",f"title3 {string(sub)};",
              "footnote1 j=l \"StatDesk / analysis.sas / &sd_job / SAS &sysvlong4\";",
              f"footnote2 j=l {string(context['generated']+' | '+context['author'])};"]
    for i, text in enumerate(notes(plan),3):
        output.append(f"footnote{i} j=l {string(text)};")
    output.extend(["%dump(metrics,label value);","%dump(numbers,key raw :best32.);",
                   "title4 '结果摘要';","proc report data=metrics nowd; columns label value;",
                   "define label / display '指标'; define value / display '结果';run;"])
    for index,(ds,heading,headers) in enumerate(specs(plan),1):
        cols=" ".join(f"c{i}" for i in range(1,len(headers)+1))
        output.extend([f"%dump({ds},{cols});",f"title4 {string(str(index)+'. '+heading)};",
                       f"proc report data={ds} nowd; columns {cols};"])
        output.extend(f"define c{i} / display {string(label)};" for i,label in enumerate(headers,1))
        output.extend(["run;",f"%step(report{index});"])
    output.extend(["ods html close;","title;footnote;"])
    return "\n".join(output)


def graph_program(plan,context):
    k=plan.tool
    oid=plan.output_id or OUTPUTS[k]
    scope="模拟数据" if context["demo"] else "内部分析"
    heading=f"{context['code']}   /   {oid}   /   {scope}"
    unit=f" ({plan.unit})" if plan.unit and k!="binary" else ""
    xlabel="时间" if k=="survival" else FIGURES[k]
    subtitle=FIGURES[k]+"与 95% 置信区间"
    graph=template({"survival":"kmgraph","mmrm":"mmgraph"}.get(k,"effectgraph"))
    # Substitutions are fixed SAS single-quoted literals and cannot create SAS statements.
    graph=graph.replace("__EFFECT_TITLE__",string(subtitle)).replace("__XLABEL__",string(xlabel+unit))
    foot="右删失以 + 表示" if k=="survival" else "REML / UN / Kenward-Roger" if k=="mmrm" else "另一组减去对照组（"+plan.control+"）"
    return (f'title1 font="Microsoft YaHei" height=11pt {string(heading)};\n'
            f'footnote1 font="Microsoft YaHei" height=8pt {string(foot)};\n'+graph)


def compile_program(plan,maps,context):
    k=plan.tool
    code=[variables(plan,maps)]
    if k not in ("size","sap"):
        code.append(template("selection"))
    if k in COMPARE:
        code.append(template("compare"))
    if k=="mmrm":
        code.append("data sd_visits; length visit_name $256;")
        for i,label in enumerate(plan.visits,1):
            code.append(f"vnum={i};visit_name={literal(label)};output;")
        code.append("run;")
    if k in COMPARE or k in {"size","mmrm"}:
        code.append("ods html file='procedures.html' encoding='utf-8' style=journal;")
        code.append(template("means" if k in {"welch","ancova"} else k))
        code.append("ods html close;")
    elif k=="ae":
        code.append(template("ae"))
    elif k=="qc":
        code.append(quality_program(plan,maps[0]))
    elif k=="baseline":
        code.append(baseline_program(plan,maps[0]))
    elif k=="sap":
        code.append(template("sap"))
    code.append(reports(plan,context))
    if k in FIGURES:
        code.append(graph_program(plan,context))
    if k in {"ancova","ae"}:
        code.append(template("crosscheck_"+k))
    return "\n".join(code)


def numeric(value):
    if value.strip() in ("", ".", "_"):
        return None
    v=float(value)
    if not math.isfinite(v):
        raise ValueError("SAS nonfinite number")
    return v


def arm_tables(title, headers, cells):
    """Lay out SAS report cells by arm. Keep SAS order, denominators and displayed precision."""
    total = next((i for i,row in enumerate(cells) if row[2]=="总体"),0)
    if not total:
        raise DeskError("SAS 输出中缺少独立的总体列。")
    arms = [r[2:4] for r in cells[:total+1]]
    columns = [f"{arm} (N={n})" for arm,n in arms]
    rows = []
    for i in range(0,len(cells),len(arms)):
        line = cells[i:i+len(arms)]
        if [r[2:4] for r in line] != arms or any(r[:2]!=line[0][:2] for r in line):
            raise DeskError("SAS 输出中组别与行标题未对齐。")
        rows.append([*line[0][:2],*[r[4] if len(r)==5 else f"{r[4]} [{r[5]}]" for r in line]])
    for i in range(0,total,3):
        end = min(i+3,total)
        yield {"title":title+(f" · 第 {i//3+1} 组列" if total>3 else ""),
               "headers":[*headers[:2],*columns[i:end],columns[-1]],
               "rows":[[*r[:2],*r[i+2:end+2],r[-1]] for r in rows]}


def collect_result(folder,plan):
    numbers={k:numeric(v) for k,v in read_rows(folder,"numbers",2)}
    rows=[{"label":key,"value":val} for key,val in read_rows(folder,"metrics",2)]
    result={"tool":plan.tool, "title":plan.title or TOOLS[plan.tool], "notes":notes(plan),
            "metrics":rows,"numbers":numbers,"tables":[],"chart":None}
    if plan.tool in {"ancova","ae"}:
        (method,units,tolerance),=read_rows(folder,"crosscheck",3)
        result["crosscheck"]={"method":method,"units":int(units),"tolerance":float(tolerance)}
    if plan.tool in FIGURES:
        image=folder/"figure.png"
        if not image.exists() or not image.read_bytes().endswith(b"IEND\xaeB\x60\x82"):
            raise DeskError("SAS 未生成完整的 ODS 图形。")
        result["figure"]=FIGURES[plan.tool]
    for ds,heading,headers in specs(plan):
        cells=read_rows(folder,ds,len(headers))
        if any(re.fullmatch(r"\*{3,}",c) for row in cells for c in row):
            raise DeskError("输出显示宽度不足，请复核数值范围。")
        if ds in {"baseline","safety"}:
            result["tables"].extend(arm_tables(heading,headers,cells))
        else:
            result["tables"].append({"title":heading,"headers":headers,"rows":cells})
    if plan.tool in COMPARE:
        arms=read_rows(folder,"arms",5)
        if [r[0] for r in arms]!=["0","1"]:
            raise ValueError("treatment mapping")
        numbers.update(groups=[r[1] for r in arms],excluded=[int(r[3]) for r in arms],
                       included=[int(r[4]) for r in arms],population=[int(r[2]) for r in arms])
    if plan.tool in ("welch","ancova","mmrm"):
        result["chart"]={"kind":"interval","label":rows[1]["label"],"value":numbers["difference"],
                         "lower":numbers["lower"],"upper":numbers["upper"]}
        if plan.tool=="mmrm":
            result["chart"]["label"] = plan.target_visit+"调整均值差"
    if plan.tool=="survival":
        series = [{"name":label,"points":[],"risk":[]} for label in numbers["groups"]]
        for group,day,prob,censor,lo,hi in read_rows(folder,"km",6):
            series[int(group)]["points"].append([numeric(v) for v in (day,prob,censor,lo,hi)])
        for group,t,n in read_rows(folder,"riskset",3):
            series[int(group)]["risk"].append([float(t),int(n)])
        for group,med,lo,hi in read_rows(folder,"medians",4):
            series[int(group)]["median"]=numeric(med)
        if any(not g["points"] or "median" not in g or len(g["risk"])!=(len(plan.risk_times) or 6) for g in series):
            raise ValueError("Incomplete time-to-event outputs")
        result["chart"]={"kind":"km","series":series,"unit":plan.unit}
        result["tables"].append({"title":"在险人数（各时点发生事件和删失之前）",
            "headers":[f"时间（{plan.unit}）",*[f"{t:.12g}" for t,_ in series[0]["risk"]]],
            "rows":[[g["name"],*[str(n) for _,n in g["risk"]]] for g in series]})
    return result


def source_tables(plan,tables):
    if plan.tool=="sap":
        return [{"columns":["section","text"],"rows":[{"section":f"{i}. {title}",
                "text":re.sub(r"[\r\n\t]+"," ",plan.sap.get(key,"")).strip()}
                for i,(key,title) in enumerate(SAP_FIELDS.items(),1)]}]
    return tables


def analyse(plan: Plan,tables,inputs,study,author, *, reference=None,training=False):
    validate(plan,tables)
    tables=source_tables(plan,tables)
    context={"code":study["code"],"demo":bool(study["demo"]) or training,"author":author,
             "generated":datetime.now(timezone.utc).isoformat(timespec="seconds")}
    audit={**context,"application":VERSION,"plan":plan.model_dump(exclude_defaults=True),"inputs":inputs,
           "procedure":plan.procedure,"output_id":plan.output_id or OUTPUTS[plan.tool]}
    if reference:
        audit["reference"] = reference[0]
    result,meta,archive=execute(tables,lambda maps:compile_program(plan,maps,context),
                                lambda path:collect_result(path,plan),audit=audit,
                                reference=reference[1] if reference else None)
    result["sas"]={**meta,"procedure":audit["procedure"], "output_id":audit["output_id"],"generated":context["generated"]}
    if training:
        result["sas"]["training"]=True
    return result,archive


def baseline_program(plan,mapping):
    code=[template("baseline")]
    for variable_type in ["continuous","categorical"]:
        for name in getattr(plan,variable_type):
            code.append(f"%{variable_type}({mapping[name]},{len(code)});")
    code.append(f"""
proc sort data=longtbl out=baseline;
 by vorder sorder total c3;
run;
%step(baseline);
data metrics;
 length label $100 value $200;
 %metric(纳入人数,put(&n_selected,12.)); %metric(治疗组数,put(&n_groups,12.));
 %metric(连续变量,put({len(plan.continuous)},12.)); %metric(分类变量,put({len(plan.categorical)},12.));
run;
data numbers;
 length key $32 raw 8;
 %number(subjects,&n_selected); %number(groups,&n_groups);
run;
""")
    return "\n".join(code)


def quality_program(plan,mapping):
    code=[template("profile"),f"%profile(cohort,1,{' '.join(mapping.values())});",
          """data completeness;
 set sd_profile;
 length c1 $300 c2-c5 $60;
 select(col);"""]
    for name,alias in mapping.items():
        code.append(f"  when ('{alias}') c1={literal(name)};")
    code.append("""
  otherwise do; put 'SD_FAIL:QUALITY';abort cancel;end;
 end;
 if n=missing_n then c2='空列';
 else if n=missing_n+numeric_n then c2='数值'; else c2='字符';
 c3=strip(put(distinct_n,12.));c4=strip(put(missing_n,12.));c5=cats(put(missrate,8.2),'%');
run;
proc sql noprint;
 select sum(missing_n),count(*) into :n_missing trimmed,:n_cols trimmed from sd_profile;
quit;""")
    keys = plan.keys or ([plan.subject] if plan.subject else [])
    counts = [("总缺失单元格","n_missing")]
    if keys:
        valid=" and ".join(f"not missing({mapping[k]})" for k in keys)
        code.append(f"""
proc sort data=cohort(where=({valid})) out=first_key dupout=duplicates nodupkey;
 by {" ".join(mapping[k] for k in keys)};
run;
proc sql noprint;
 select count(*) into :duplicates trimmed from duplicates;
 select count(*) into :missing_keys trimmed from cohort where not({valid});
quit;""")
        counts.extend([("联合键缺失行","missing_keys"),("重复键多余行","duplicates")])
    if plan.subject:
        code.append("proc sql noprint;select sum(missing(&subject)) into :noid trimmed from cohort;quit;")
        counts.append(("受试者编号缺失行","noid"))
    if plan.group:
        code.append("proc sql noprint;select sum(missing(&arm)) into :nogroup trimmed from cohort;quit;")
        counts.append(("分组缺失行","nogroup"))
        if plan.subject:
            code.append("""proc sql noprint;
 select count(*) into :conflicts trimmed from
 (select &subject from cohort where not missing(&subject)
  group by &subject having count(distinct &arm)>1) as inconsistent;
quit;""")
            counts.append(("同一受试者分组不一致","conflicts"))
    for name,var in mapping.items():
        flag=name.lower()
        if flag in {"fasfl","saffl","ittfl","pprotfl","ppsfl","trtemfl"}:
            key="flag_"+flag
            code.append(f"""proc sql noprint; select sum({var} not in (' ','Y','N')) into :{key} trimmed from cohort;quit;""")
            counts.append((flag.upper()+" 标记超出 Y/N/空值",key))
    code.append("%step(qc);\ndata structural; length c1 $256 c2 $40;")
    for title,v in counts:
        code.append(f" c1={literal(title)};c2=strip(put(&{v},12.));output;")
    code.append("""run;
data metrics;
 length label $100 value $200;
 %metric(记录数,put(&n_selected,12.)); %metric(变量数,put(&n_cols,12.));
 %metric(缺失单元格,put(&n_missing,12.));""")
    code.append("%metric(重复键多余行,put(&duplicates,12.));" if keys else "%metric(重复键多余行,'未指定');")
    code.append("run;\ndata numbers;length key $32 raw 8;\n%number(selected,&n_selected);")
    for _,var in counts:
        code.append(f" %number({var},&{var});")
    code.append("run;")
    return "\n".join(code)
