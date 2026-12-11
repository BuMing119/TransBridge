# S05 工程激活、提交许可与租约

活动工程、切换令牌、导出租约和代际由 `ProjectLifecycleService` 在同一把锁内管理。复核发现提交许可规则散落在变体、内容和保存确认入口。变体或非空内容更新未获执行时曾报告成功，空更新则报告拒绝。复现后将同步许可集中到 `_publish_guarded`，一次调用仅可发布一次；被拒绝或过期的回调无法更新状态。新建与普通切换共用锁内激活步骤，分别保留自己的持久化和回滚流程。

租约注册、权限核对与单次消费归入 `ExportLeaseRegistry`；由生命周期持已有锁调用，活动工程删除时在同一临界区清空。全局唯一令牌仍由生命周期发放。切换准备和导出租约返回独立回执，修改回执不会污染内部登记。通过公开入口核对被拒绝后的修订、代际、事件和实际租约。运行 `uv run pytest tests/application/projects tests/persistence/v2/test_project_provisioning.py tests/persistence/v2/test_lifecycle_save_transactions.py -q`。保存协议与锁范围仍由原服务持有；扩展保存后端时，再检查分段写盘、延迟确认和重新进入同一锁的顺序。
