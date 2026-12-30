"""Additional synthetic intake set written after selecting the 2.1 routing prompt.

These utterances are a descriptive challenge for this build, not independent validation.
The application must not write tasks, run analyses or send case reports. SAS scores the outcomes.
"""
from assess_intake import assess

INCOMING=[
    ("A01","dm","qc","ADSL 这批传输帮忙看看有没有同一个受试者占了两行？"),
    ("A02","dm","qc","请按列列出 ADVS 的空值个数，顺便检查复合键是否唯一。"),
    ("A03","dm","qc","Check for duplicate records at visit level in the new transfer."),
    ("A04","dm","qc","List blank values for each variable in file ADLB."),
    ("A05","dm","clarify","数据字典明早发，先帮我们看下交接安排。"),
    ("A06","dm","manual","LOCF 插补之后把差异发回。"),
    ("A07","dm","clarify","旧的查重报告先不要再出。"),
    ("A08","dm","clarify","请帮我们拟定一份统计分析计划初稿。"),
    ("B01","mw","survival","For the report I need a Kaplan-Meier curve of event-free survival."),
    ("B02","mw","binary","请补充 T14.2.7 缓解率的风险差及区间。"),
    ("B03","mw","baseline+mmrm","T1.2.1 人口学描述统计。T2.1.9 对持续改善评分按 MMRM 分析。"),
    ("B04","mw","ancova","For week 24 use analysis of covariance with the baseline score as covariate."),
    ("B05","mw","welch","请采用 Welch 方法比较两个独立组的变化量。"),
    ("B06","mw","manual","两周期交叉设计的配对 t 检验结果用于补充报告。"),
    ("B07","mw","sap","能否根据已批准的方案拟定 SAP？"),
    ("B08","mw","clarify","请帮忙把上一轮的输出解释一下，给医学部看。"),
    ("C01","pm","progress","Which milestones are behind schedule this week?"),
    ("C02","pm","progress","请汇总各项目按计划应交却还没交的输出。"),
    ("C03","pm","size","Estimate sample size for an equal allocation trial with a continuous outcome."),
    ("C04","pm","progress","T14.1.1 基线表目前谁负责，延期了吗？"),
    ("C05","pm","progress","What's the status of the scheduled TFL package?"),
    ("C06","pm","manual","Please plan sample size for a binary endpoint with two independent proportions."),
    ("C07","pm","clarify","给会议留一个小时做内部讨论。"),
    ("C08","pm","size","比较两个独立治疗组的平均降幅，测算达到九成把握度需要的样本量。"),
    ("E01","pv","ae","按 MedDRA v27.1，列出各组不良事件受试者数和例次，参见 T14.3.8。"),
    ("E02","pv","ae","How many participants had at least one treatment-emergent adverse event?"),
    ("E03","pv","ae","Summarize SAEs by SOC and preferred term across treatment groups."),
    ("E04","pv","clarify","请先不要统计 TEAE，等核对结束再说。"),
    ("E05","pv","external","请在专用系统中提交 SUSAR 个例。"),
    ("E06","pv","external","Please file an individual case safety report."),
    ("E07","pv","ae","请核对治疗期内每个 PT 发生过事件的人数，另列事件总次数。"),
    ("E08","pv","clarify","生成各组基线特征表供安全性讨论。"),
]


def test_new_department_phrasings():
    assess(INCOMING)
