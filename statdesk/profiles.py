"""SAS-derived variable dictionaries and a bounded picker for categorical levels."""
from .sas_engine import execute, read_rows, template
from . import DeskError


def profiles(tables, *, audit=None):
    def build(maps):
        return template("profile") + "\n" + "\n".join(
            f"%profile(sd_input{i},{i},{' '.join(mapping.values())});"
            for i,mapping in enumerate(maps,1))

    def collect(folder):
        result=[]
        for i,table in enumerate(tables,1):
            n,p,total = map(int,read_rows(folder, f"summary{i}",3)[0])
            if n!=len(table["rows"]) or p!=len(table["columns"]):
                raise DeskError("SAS 读取的记录数或列数与输入不一致。")
            fields=[]
            for name,row in zip(table["columns"],read_rows(folder, f"profile{i}",6),strict=True):
                _,_,unique,missing,numeric,rate=row
                levels=[]
                if int(unique)<=50:
                    levels=list(dict.fromkeys(r[name] for r in table["rows"] if r[name]))
                    if len(levels)!=int(unique):
                        raise DeskError("SAS 和文件中的不同取值数量不一致，请检查编码。")
                    if any(len(v)>100 for v in levels):
                        levels=[]
                fields.append({"name":name,"unique":int(unique),"missing":int(missing),
                               "missing_rate":float(rate), "numeric":numeric=="1",
                               "levels":levels})
            result.append({"n":n,"p":p,"missing":total,"fields":fields,"engine":"SAS"})
        return result
    return execute(tables,build,collect,audit=audit,require_report=False)
