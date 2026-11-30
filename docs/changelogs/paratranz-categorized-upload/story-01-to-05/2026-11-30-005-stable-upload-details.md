# 上传详情展开时保持窗口大小，并明确重试范围

2026-11-30 · paratranz-categorized-upload / S04 上传选择与进度，关联 S26 手动补传

「补传 2 个文件」改为「重试未完成的文件（2）」。数量取自回执中的可重试文件数，点击后重新核验云端并接续未完成的文件及分片。结果窗口有逐文件详情时预留显示空间，点击「查看详情」或「收起详情」时，窗口和底部按钮保持原位。[前次上传结果窗口改版](2026-11-30-004-upload-result-window.md)

## 实现与回归

- 修改 `upload_transfer_view.py`。详情使用共享的 `TaskDetailsText`，`show_details` 按回执是否包含详情决定是否占位，展开时可滚动阅读。进入下一轮上传时清空旧详情并释放预留空间。
- 修改 `categorized_upload_dialog.py`。移除由详情开关触发的窗口尺寸调整，返回文件选择时重置详情；`_sync_controls` 按当前重试数量生成按钮文案。
- 更新 `test_categorized_upload_dialog.py`，在默认和手动放大的窗口中反复切换详情，断言窗口和底部按钮的位置与尺寸保持稳定，并验证 100 行详情可滚动。更新 `test_categorized_upload_retry.py`，检查剩余 1 个、2 个文件时的按钮文字。
- 同步 [FR3.4.2](../../../requirements.md)、[上传执行与恢复说明](../../../dev/paratranz-categorized-upload.md) 和[计划 S26](../../../../plans/paratranz-categorized-upload/plan.md#s26-上传结束后手动补传未完成文件)。

## 实现阶段验证

Windows Qt 离屏预览使用 125% 缩放。在含两项待重试文件的示例中，展开和收起详情的窗口均为 560 × 232 逻辑像素，底部按钮位置相同。联合回归 45 项通过，Ruff、格式和 Git 差异检查通过。[完整验证命令](../../ai-task-lifecycle-history/story-01-to-04/2026-11-30-004-stable-task-records.md#实现阶段验证)

本次界面增量未向线上 ParaTranz 写入文件。已知遗留项：无。
