"""Audit and recheck authority around a local SAS call without holding a write lock."""
from contextlib import contextmanager
from urllib.parse import quote

from fastapi import Response

from . import VERSION, DeskError, sas_engine as sas, storage as store
from .access import lock_project
from .data import read_table, sha
from .profiles import profiles


@contextmanager
def sas_job(db,pid,user):
    db.commit()
    try:
        yield
    except sas.SASFailure as exc:
        db.execute("INSERT INTO sas_failures VALUES(?,?,?)",(exc.job,pid,exc.log))
        store.audit(db,pid,user["id"],"SAS 阻断",f"{exc.job} · {exc}")
        db.commit()
        raise
    lock_project(db,pid,user)


def import_table(db,study,user,name,body,*,reuse=False):
    pid=study["id"]
    digest=sha(body)
    existing=db.execute("SELECT id FROM files WHERE pid=? AND kind='table' AND sha=?",(pid,digest)).fetchone()
    if existing:
        if not reuse:
            raise DeskError("该文件已在此项目中，内容一致，无需重复导入。",409)
        lock_project(db,pid,user)
        return existing["id"]
    content=read_table(name,body)
    with sas_job(db,pid,user):
        dictionaries,meta,archive=profiles([content],audit={
            "application":VERSION,"code":study["code"],"name":name,"sha":digest,"author":user["name"],
            "procedure":"SQL","generated":store.now()})
    return store.add_file(db,pid,user["id"],"table",name,digest,content,{**dictionaries[0],"sas":meta},archive)


def attachment(content,mime,filename):
    return Response(content,media_type=mime,headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})
