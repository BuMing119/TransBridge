# Nexus Mods 主导航改用官方图标

2027-01-02 · Epic `nexus-mods-integration` · [S03　从我的 Mod 或官网链接选择文件](../../../../plans/nexus-mods-integration/plan.md) · [FR37](../../../requirements/nexus-mods-integration.md) · [上次桌面界面改版](../story-01-to-27/2027-01-01-002-desktop-ui.md)

左侧的「Nexus Mods」原先和「制作汉化包」共用包裹图标，容易混淆。现在服务入口使用官方标志，与 ParaTranz 同为 18 像素，随主题和选中状态变色。打包操作保留包裹图标。页面顺序、快捷键和工程数据均未改变。

## 文件变更

- 新增 [nexus-mods.svg](../../../../src/transbridge/ui/assets/nexus-mods.svg)。保留 [Nexus Mods 官方单色标志](https://github.com/Nexus-Mods/NexusMods.App/blob/main/docs/images/nexus-logo-white.svg) 的五条路径，调整方形画布留白和外轮廓线宽，使用 `currentColor` 着色，让小尺寸下的四支箭头仍能分辨。
- 修改 [tabler_icons.py](../../../../src/transbridge/ui/foundation/tabler_icons.py)。`_svg_template` 按图标名缓存 SVG 模板，避免每种颜色重复读文件。`tabler_pixmap` 用当前调色板颜色替换 `currentColor`，沿用原有的高分屏渲染流程。
- 修改 [navigation_rail.py](../../../../src/transbridge/ui/shell/navigation_rail.py)。`NavigationRail.__init__` 将 Nexus Mods 页面的图标从 `package` 换为 `nexus-mods`，保留页面编号 3。
- 修改 [transbridge.spec](../../../../transbridge.spec)。在 `Analysis.datas` 中增加 SVG，确保桌面包按 `transbridge/ui/assets/nexus-mods.svg` 加载图标。
- 修改 [test_navigation_rail_visual_polish.py](../../../../tests/ui/test_navigation_rail_visual_polish.py)。新增 `test_nexus_navigation_uses_themed_logo_instead_of_package`，在浅色和深色主题下检查与 ParaTranz 的尺寸一致性、普通和选中状态的颜色、透明边角及与包裹图标的区别。

## 验证

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/ui/test_navigation_rail_visual_polish.py tests/ui/foundation/test_tabler_icons.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/nexus/test_shell.py tests/packaging/test_package_baseline.py -q
$env:QT_SCALE_FACTOR="1.5"
uv run --offline --no-sync --no-cache pytest tests/ui/test_navigation_rail_visual_polish.py -q -k nexus_navigation
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
~~~

相关测试 69 项通过。150% 缩放下复测新增用例，浅色和深色各 1 项通过。Ruff 检查和格式检查均通过。

用 Qt 离屏渲染核对了 100% 和 200% 缩放下两个服务入口的选中与未选中效果。逐条比对 SVG 路径，五条均与官方源文件一致。编译检查 `transbridge.spec`，并用 PyInstaller 的 `format_binaries_and_datas` 核对了资源目标路径。

## 遗留项

未重新构建安装包，尚未在安装后的应用中复核图标。
