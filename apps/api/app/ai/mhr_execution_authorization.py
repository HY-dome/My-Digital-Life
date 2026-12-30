"""MHR Runtime 动作执行授权门。

在服务端签名凭证、可信资产摘要和撤销检查完成前，MHR Rig 动作执行必须 fail closed。
通用非 MHR Rig 的既有沙盒动作流程不受此门影响。
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import BodyRigRecord


class MhrExecutionAuthorizationError(PermissionError):
    """MHR Runtime 缺少可验证执行凭证。"""


def require_mhr_execution_credential(
    db: Session, *, entity_id: str, rig_id: str
) -> None:
    rig = db.scalar(
        select(BodyRigRecord).where(
            BodyRigRecord.rig_id == rig_id,
            BodyRigRecord.entity_id == entity_id,
        )
    )
    if rig is None:
        raise MhrExecutionAuthorizationError("MHR Runtime rig is unavailable")
    if rig.rig_format != "mhr_global_converted_v1":
        return

    # Intentionally deny all MHR-converted rigs until a server-side credential
    # verifier is implemented and bound to the exact approved asset revisions.
    raise MhrExecutionAuthorizationError(
        "MHR 动作执行已安全锁定：服务端签名映射凭证、可信资产摘要及撤销检查尚未全部部署"
    )
