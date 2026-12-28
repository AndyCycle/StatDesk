"""A reproducible, fictional two-arm study. No patient or sponsor data."""
import random

from .data import table_from_rows

CODE = "HZN-204"
TITLE = "降压治疗的随机双盲对照研究"
PROTOCOL = """HZN-204 · 演示方案 v1.0
以下内容均为虚构，仅供工作台操作演示。
1. 研究设计
两组平行随机、双盲、安慰剂对照，计划随访 12 周。模拟数据仅供演练，不支持临床判断。
2. 分析人群
全分析集 FAS 以 FASFL=Y 标记。安全集以 SAFFL=Y 标记。疗效分析按计划治疗组 TRT01P，安全性按实际治疗组 TRT01A。
3. 主要终点
第 12 周坐位收缩压相对基线的变化值 CHG（mmHg）。试验组减安慰剂组，以 BASE 为协变量，进行双侧 ANCOVA，报告调整均值差及 95% 置信区间。
4. 缺失处理
演练采用完整病例，报告排除人数。正式研究应按预先明确的估计目标、伴发事件策略及敏感性分析执行。
5. 探索性终点
应答 RESP=Y。首次达到目标的时间为 AVAL（天），CNSR=0 表示事件，1 表示右删失。曲线表示尚未达到目标的概率。
6. 安全性
ADAE 中仅统计 TRTEMFL=Y 的治疗期间出现的不良事件，按安全集组内总人数计算发生率。同一受试者在每个 SOC 和 PT 下分别计一次。
"""


def demo_tables():
    rng = random.Random(204)
    subjects = [["USUBJID", "TRT01P", "TRT01A", "FASFL", "SAFFL", "AGE", "SEX", "BMI",
                 "BASE", "WEEK12", "CHG", "RESP", "AVAL", "CNSR"]]
    events = [["USUBJID", "AESEQ", "AEBODSYS", "AEDECOD", "TRTEMFL", "AESER"]]
    visits = [["USUBJID", "TRT01P", "FASFL", "PARAMCD", "AVISIT", "BASE", "AVAL", "CHG"]]
    ae_terms = [("胃肠系统疾病", "恶心"), ("神经系统疾病", "头痛"), ("神经系统疾病", "头晕"),
                ("胃肠系统疾病", "腹泻"), ("全身性疾病", "乏力")]
    for i in range(160):
        subject = f"HZN-{i+1:03d}"
        treated = i % 2
        arm = "试验组" if treated else "安慰剂组"
        fas = "Y" if i < 152 else "N"
        saf = "Y" if i < 158 else "N"
        age, sex = rng.randint(36, 79), rng.choice(["男", "女"])
        bmi = round(rng.gauss(24.8, 3.3), 1)
        base = round(rng.gauss(154, 8), 1)
        change = round(rng.gauss(-4 - 3.5*treated - .22*(base-154), 8.7), 1)
        missing = i in {6, 15, 23, 74, 89, 124} or fas == "N"
        follow = None if missing else round(base+change, 1)
        response = None if missing else ("Y" if follow < 140 else "N")
        time = int(rng.expovariate(1/(85-19*treated)))+1
        limit = rng.randint(42, 84) if missing else 84
        subjects.append([subject, arm, arm if saf == "Y" else "", fas, saf, age, sex, bmi, base, follow,
                         None if missing else change, response, min(time, limit), int(time > limit)])
        for week in (4, 8, 12):
            diff = round(change*week/12+rng.gauss(0, 2.5), 1) if week != 12 else change
            absent = missing and week == 12
            visits.append([subject, arm, fas, "SBP", f"第 {week} 周", base,
                           None if absent else round(base+diff, 1), None if absent else diff])
        if saf == "Y" and rng.random() < 0.35 + .07*treated:
            for seq in range(1, rng.randint(2, 4)):
                events.append([subject, seq, *rng.choice(ae_terms),
                               "Y" if rng.random() < .94 else "N", "Y" if rng.random() < .03 else "N"])
    return [("ADSL.csv", table_from_rows(subjects)), ("ADAE.csv", table_from_rows(events)),
            ("ADVS.csv", table_from_rows(visits))]
