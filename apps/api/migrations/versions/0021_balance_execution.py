"""兼容历史迁移链：执行字段已由 0020_balance_control 创建。

该迁移保留 revision 节点以兼容已记录的迁移历史；不得重复添加列或重建约束。
"""

revision = "0021_balance_execution"
down_revision = "0020_balance_control"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0020_balance_control 已包含 executed 状态及执行审计字段。
    # 此节点有意为空，避免 SQLite 重建表时触发循环依赖并重复创建列。
    pass


def downgrade() -> None:
    # 不删除由 0020_balance_control 管理的字段。
    pass
