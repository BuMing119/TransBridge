# ParaTranz 上传进度与结果窗口

2026-11-30 · paratranz-categorized-upload / S04 上传选择与进度

普通、分类、单插件和批量上传共用同一套窗口切换。提交后收起文件选择，按已处理文件数显示进度。结束后进度条消失，只留下结果、按需展开的详情和可用操作。「完成」关闭窗口，部分完成时「补传 N 个文件」继续上次上传，也可返回调整范围。

## 文件变更

- 修改 `categorized_upload_dialog.py`，后台预览结束后进入选择，上传或补传后显示紧凑运行视图，再以最终回执替换进度。取消等待在途请求收尾。
- 新增 `upload_transfer_view.py`，显示文件计数、进度、结果与有界详情。修改 `upload_mode_dialog.py`，集中保留强制覆盖确认，首次上传和补传按各自的实际策略判断。
- 更新 `test_categorized_upload_dialog.py` 验证隐藏选择、成功关闭、错误、取消和详情；`test_categorized_upload_retry.py` 验证按原范围补传；`test_force_upload_confirmation.py` 核对强制覆盖的确认路径。
- 同步 [FR3.4.2](../../../requirements.md)、[执行与恢复说明](../../../dev/paratranz-categorized-upload.md)和[计划](../../../../plans/paratranz-categorized-upload/plan.md)。

## 验证范围

使用 125% 缩放及项目主题检查两个入口的 Qt 离屏渲染。在测试条件下，850 × 700 的选择窗口收至 560 × 105 的运行窗口，结果为 560 × 144，展开详情后为 560 × 310（逻辑像素）。检查了进度数字、补传数量、详情与完成按钮。上传检查点、文件格式及云端写入策略沿用原有实现。

联合回归命令及结果见[同次 AI 任务窗口记录](../../ai-task-lifecycle-history/story-01-to-04/2026-11-30-003-compact-progress-and-outcome.md)。未使用真实账号上传。
