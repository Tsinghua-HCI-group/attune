# Attune desktop

使用成品请看 [START.txt](START.txt)。桌面端运行独立的本地 Python 服务，优先监听 127.0.0.1 的 18765 端口，端口占用时由系统分配。历史存储在用户目录的 attune.db，和源码版 data/attune.db 分开。每次启动应用，后端诊断写入同目录的 server.log。退出时通过关闭输入管道通知后端保存并退出。

## 为同学构建

构建电脑需要 Python 3.11、Node.js 24、npm 和联网下载依赖。Mac 还需要 Xcode Command Line Tools。使用与分发目标一致的系统和架构。请在独立环境使用 desktop/requirements.txt，避免安装两个提供 cv2 的包。

- Windows x64 可在解压后的项目中双击 desktop/build-windows.cmd。需要安装带 py 启动器的 Python 3.11 x64 和 Node.js 24 x64。建议使用较短的目录，例如 C:\Attune。成功后只需分发 dist/Attune-Windows-x64.zip。
- Apple Silicon Mac 请使用 macOS 14.5 或更高版本。构建命令如下。

```sh
python3.11 -m venv .venv-desktop
source .venv-desktop/bin/activate
python -m pip install -r desktop/requirements.txt
npm ci --prefix desktop --ignore-scripts
python -m pytest -q
python desktop/freeze.py
node desktop/package.mjs
python desktop/release.py
```

输出为 dist/Attune-Mac-Apple-Silicon.zip。修改 static、attune 或服务入口后需要重新运行 freeze.py。修改窗口代码后从 package.mjs 开始。打包会替换 dist 下对应平台的构建目录。Electron 下载文件按平台验证 SHA-256。Mac 版采用本地临时签名，未做 Apple 公证，Windows 版没有商业签名。

## GitHub Actions

将源码和 .github/workflows/desktop.yml 保存在仓库默认分支后，在 Actions 中手动运行 Build Attune desktop。各系统独立构建，成功后在 Artifacts 中下载，解压外层归档后再分发内部 zip。工作流不会自动发布版本。

release.py 启动打包后的应用，使用临时空白档案验证主浮窗同步、长任务名、计时、Refocus、评分和下载。相机测试用 Matplotlib 自带的静态样本生成视频流，模拟权限、遮挡、断线及释放。测试不会调用物理摄像头。真机复核步骤见[地球版验收表](../docs/EARTH_GUIDE_V2_QA.md)。

## 测试数据交付

每名测试人员在独立系统账户中使用同一档案。History 显示固定研究编号，用于区分各测试人员。
结束本轮后可选择填写自评。点击 Export study ZIP 保存当前档案全部已结束的 Earth 会话。
请只收集这个研究 ZIP。个人 JSON 可能包含私人文字。若多人共用同一个档案，记录会混在一起。
每个 ZIP 有 sessions、events、eyes、ratings、refocus、probes、probe_answers 七份 CSV、说明和行数清单。
重复收到同一人的包时，用新包替换旧包。结束自评在 sessions 中，等待 AI 时的评分在 ratings 中。
不需要 Ollama 就可以采集结束自评。纯计时不会记录眼部或空闲样本。
研究包包含精确时间，使用随机代号，不能视为完全匿名。文件保留在本机，应用不自动上传。

refocus.csv 每行对应一次建议或尝试。按 study_code、session_id、attempt_id 识别记录，
retry_of 可追溯前一次尝试。用 mark_id 关联 events.csv 的 event_id。完成小步骤不代表已恢复。
用户点 Finish 或 Continue 后，可选择是否已回到任务，自评不会暂停主计时。
pre 和 post 窗口最多各一分钟，不复制逐帧数据。分析前请检查覆盖率、窗口长度及相邻尝试是否重叠。

v4 用 pause_id 关联暂停与恢复，wait_id 关联 AI 事件和评分。ratings.csv 给出请求前 60 秒有效时长、暂停期间有效时长、覆盖率和闭眼比例。个人校准值和结束时间见 sessions.csv。缺失值留空，0 可能是有效回答。详见包内 README.txt。

[自动问卷开关、测试入口与 v4 数据说明](../docs/CHECK_INS.md)
