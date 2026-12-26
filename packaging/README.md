# 安装与运行

HRS提供Windows浏览器便携包及标准Python安装形式，使用同一应用核心。

## Windows便携包

完整解压后，双击“启动编辑器.vbs”。程序自带Python和匹配的Word组件，日常编辑无需另外安装Python或Node。升级前退出旧程序，保留工程、附件和data目录。

Word原生组件适配Windows x64 / CPython 3.13；使用其他Python环境时，需要匹配的原生依赖。原生公式可按提示选择已有Pandoc。

## 标准Python安装

Python要求3.12及以上。分发名为hrstudio，启动命令为hrs，Python模块为html_report_studio。

```powershell
python -m pip install --upgrade hrstudio
hrs --version
hrs info
hrs start
```

也可通过 `python -m pip install /path/to/hrstudio-<version>-py3-none-any.whl` 安装发行附件，或在源码目录执行 `python -m pip install .`。`pyproject.toml` 和 `setup.py` 声明安装所需的元数据与资源。[PyPI](https://pypi.org/project/hrstudio/) · [GitHub Releases](https://github.com/yyyyy-9/HRS/releases)

服务只监听127.0.0.1。同一数据根可使用`hrs status`与`hrs stop`管理。`hrs info`、`hrs license`不创建用户数据；Windows默认应用状态目录为`%LOCALAPPDATA%/HTMLReportStudio`，可用`HRS_DATA_DIR`或`--data-dir`指定安装目录之外的位置。工程保存在用户选择的位置，升级或卸载不主动删除。

`hrs info` 中的 `service` 指向运行中实例，`matches` 表示版本和应用清单是否一致。版本冲突时建议保存并退出原服务，也可用 `hrs start --data-dir "./other-state"` 独立运行，或用 `hrs start --reuse-running` 明确打开已有服务。便携版 `hrs.cmd` 默认使用包目录。

快速检查使用 `hrs check <工程> --fast`。完整检查和 HTML 命令行导出需要可选 Playwright 及本机浏览器。pip 用户在 Windows x64 上解压同版 Word 组件，选择 `word_support` 目录，或设置 `HRS_WORD_SUPPORT`。独立组件使用 CPython 3.13。`hrs info` 检查组件文件，命令行转换另用 `hrs word status` 核对驱动。

源码测试入口见README_TESTS.txt，产品能力与限制见app/docs/CURRENT_STATUS.md，许可见app/LICENSING.md。
