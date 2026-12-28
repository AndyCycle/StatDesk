"""Allowed analysis specifications. User-entered text never becomes executable code."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import DeskError

SAP_FIELDS = {
    "objective": "研究目的和设计", "population": "目标人群和分析集", "treatment": "治疗条件与比较方向",
    "endpoint": "终点定义、单位和访视窗", "ice": "伴发事件与处理策略", "summary": "群体层面的汇总指标",
    "method": "主分析模型与协变量", "missing": "缺失数据处理", "sensitivity": "敏感性与补充分析",
    "multiplicity": "显著性水平和多重性控制", "safety": "安全性分析", "outputs": "表、图、列表和独立复核",
}
OUTPUTS = {"mmrm":"T14.2.5", "baseline": "T14.1.1", "ancova": "T14.2.1", "welch": "T14.2.2", "binary": "T14.2.3",
           "survival": "T14.2.4", "ae": "T14.3.1", "qc": "QC-01", "size": "DESIGN-01", "sap": "SAP"}
METHODS = {"mmrm":"MIXED", "baseline": "SUMMARY / SQL", "ancova": "GLM", "welch": "TTEST", "binary": "FREQ",
           "survival": "LIFETEST", "ae": "SQL", "qc": "SQL / SORT", "size": "POWER", "sap": "REPORT"}


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=2500, allow_inf_nan=False)
    tool: Literal["qc", "baseline", "welch", "ancova", "binary", "survival", "ae", "size", "sap","mmrm"]
    dataset_id: int | None = None
    ae_id: int | None = None
    title: str = Field("", max_length=100)
    output_id: str = Field("", pattern=r"^[a-zA-Z0-9._-]{0,40}$")
    source: str = Field("", max_length=160)
    population: str = Field("", max_length=60)
    cutoff: str = Field("", max_length=30)
    subject: str = ""
    group: str = ""
    control: str = ""
    flag: str = ""
    flag_value: str = ""
    where: dict[str, str] = Field(default_factory=dict, max_length=4)
    keys: list[str] = Field(default_factory=list, max_length=6)
    continuous: list[str] = Field(default_factory=list, max_length=30)
    categorical: list[str] = Field(default_factory=list, max_length=30)
    value: str = ""
    base: str = ""
    visit: str = ""
    visits: list[str] = Field(default_factory=list,max_length=8)
    target_visit: str = ""
    covariance: Literal["UN"] = "UN"
    event: str = ""
    other: str = ""
    censor: str = ""
    risk_times: list[float] = Field(default_factory=list,max_length=8)
    unit: str = Field("", max_length=20)
    ae_subject: str = ""
    soc: str = ""
    term: str = ""
    teae: str = ""
    teae_value: str = ""
    delta: float | None = Field(None, gt=0, le=1e9)
    sd: float | None = Field(None, gt=0, le=1e9)
    power: float | None = Field(None, gt=0.5, lt=1)
    alpha: float | None = Field(None, ge=0.0001, le=0.2)
    dropout: float | None = Field(None, ge=0, le=0.99)
    sap: dict[str, str] = Field(default_factory=dict, max_length=12)

    @property
    def procedure(self):
        if self.tool == "qc" and not (self.keys or self.subject):
            return "SQL"
        if self.tool == "baseline" and not self.continuous:
            return "SQL / SORT"
        return METHODS[self.tool]


def require(ok, reason):
    if not ok:
        raise DeskError(reason)


def validate(plan, tables):
    k = plan.tool
    if k == "sap":
        require(plan.source and any(plan.sap.values()), "请填写方案版本和至少一个计划章节。")
        require(set(plan.sap) <= SAP_FIELDS.keys(), "章节名称无效。")
        return
    if k == "size":
        require(all(v is not None for v in [plan.alpha, plan.sd, plan.delta, plan.power, plan.dropout]),
                "请填写所有样本量参数。")
        return
    primary = tables[0]["columns"]
    filters = list(plan.where) + ([plan.flag] if plan.flag else [])
    require(set(filters) <= set(primary) and len(filters) == len(set(filters)), "请检查筛选字段，条件不能重复。")
    require(not plan.flag or plan.flag_value, "请指定分析集标记值。")
    roles = [plan.subject, plan.group]
    if k == "qc":
        require(set(plan.keys) <= set(primary) and len(set(plan.keys)) == len(plan.keys), "唯一键无效。")
        roles = [name for name in roles if name]
    elif k == "baseline":
        require(plan.continuous or plan.categorical, "请至少选择一个基线变量。")
        roles.extend([*plan.continuous, *plan.categorical])
    elif k == "ae":
        require(plan.dataset_id != plan.ae_id and plan.flag and plan.teae_value, "请选择独立的事件表并指定安全集和治疗期标记。")
        event_cols = {plan.ae_subject, plan.soc, plan.term, plan.teae}
        require(len(event_cols)==4 and event_cols <= set(tables[1]["columns"]), "请核对事件表的关联键、SOC、PT 和治疗期标记。")
    else:
        require(plan.control, "请指定对照组。")
        roles.append(plan.value)
        if k in {"ancova","mmrm"}:
            roles.append(plan.base)
        if k == "mmrm":
            roles.append(plan.visit)
            require(plan.visit not in filters, "请在访视列表中指定多次访视，筛选条件中不应重复限定访视。")
            require(2<=len(plan.visits)==len(set(plan.visits)) and
                    all(v and len(v.encode())<=256 for v in plan.visits) and plan.target_visit in plan.visits,
                    "请按时间顺序列出 2 至 8 个不同的基线后访视，并从中选择目标访视。")
        if k in ("binary", "survival"):
            require(plan.event and plan.other and plan.event != plan.other, "请明确事件与非事件的两个不同编码。")
        if k == "survival":
            roles.append(plan.censor)
            require(plan.unit, "请填写生存时间单位。")
            times=plan.risk_times
            if times:
                require(2<=len(times)<=8 and times[0]==0 and times==sorted(set(times)),
                        "在险时点需从 0 开始，按递增顺序填写 2 至 8 个数值。")
    require(set(roles) <= set(primary) and len(roles)==len(set(roles)), "请选择有效列，不同变量角色不能重复。")
