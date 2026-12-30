"""A third, pre-labelled simulation for the 2.1 release candidate.

Keep expected routes fixed. This probes short handover notes after development,
not performance on independent clinical or company records.
"""
from assess_intake import assess


HANDOVER=[
    ("HD1","dm","qc","DM-115 新导出的 ADSL，同一 USUBJID 应该一行，帮忙查重。"),
    ("HD2","dm","qc","Please flag non-unique subject and visit keys in ADVS."),
    ("HD3","dm","qc","锁库演练前给我一份各变量缺失率的清单。"),
    ("HD4","dm","progress","QC-01 目前进度如何，什么时候可以给我们？"),
    ("HD5","dm","clarify","数据表我这边已经重传，麻烦对一下，跟前一版一样就行。"),
    ("HD6","dm","manual","有些指标的空值想用上次访视结果填补，之后查重。"),

    ("HW1","mw","baseline+binary","CSR 12.1 要 T14.1.2 人口学特征。12.2 放 T14.2.4 应答率和两组风险差。"),
    ("HW2","mw","ancova","For table T14.2.1 please use analysis of covariance adjusting for the pre-dose score."),
    ("HW3","mw","survival","图 F14.2.3 请画 PFS 的 K-M 曲线并给出在险人数。"),
    ("HW4","mw","mmrm","T14.2.7 这次只做 MMRM。不要做敏感性分析。"),
    ("HW5","mw","manual","按中心分层的 log-rank 作为关键次要分析，另给一张基线表。"),
    ("HW6","mw","progress","Which output tables are pending review for the CSR?"),

    ("HP1","pm","progress","各项目还有哪些今天应该交但尚未发出的表？"),
    ("HP2","pm","progress","Show me the outstanding deliverables across my studies."),
    ("HP3","pm","size","询价用，双臂连续变量、等例数，请按目标把握度估算样本数。"),
    ("HP4","pm","manual","Need the sample size for a single-arm trial with a binary primary outcome."),
    ("HP5","pm","clarify","上周报的工时和合同预算差很多，能帮忙解释吗？"),
    ("HP6","pm","progress","这周计划到期的输出和上周没做完的逾期项列一下。"),

    ("HV1","pv","ae","按治疗组及总体给出至少一次 TEAE 的例数和总次数，分 SOC、PT。"),
    ("HV2","pv","ae","Please tabulate treatment-emergent AEs by system organ class and preferred term."),
    ("HV3","pv","ae","按治疗组汇总安全集中出现不良事件的受试者人数，不要明细。"),
    ("HV4","pv","external","Please file an SAE for this case."),
    ("HV5","pv","progress","T14.3.1 已经发出了吗，有人签收了吗？"),
    ("HV6","pv","clarify","暂缓安全性汇总，待编码团队确认版本。"),
]


def test_short_department_notes():
    assess(HANDOVER)
