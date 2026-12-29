# Earth 自动状态问卷 · 试测 v1.0

本版基于 dev_lky 的 31f5b22。所有阈值是试测参数。问卷出现只说明满足提问条件，不能据此统计走神、离席或手机使用。对外提交研究 ZIP，个人 JSON 包含文字，应留在个人设备上。

## 使用方法

1. 首页点 **Automatic check-ins · Off**，将 Eye-triggered check-ins 切换到 On，选择 **Auto**。首次和旧档案都默认关闭问卷。Always passive 关闭两类自动提醒，手动 Mark 和 Refocus 保留。
2. 选择 Camera on，授权预览，开始一轮至少 5 分钟的任务。即使基线尚未学完，眼部追踪恢复时也可能出现问卷。眼部触发在纯计时、暂停、预览、撤权、演示、离结束不足 45 秒时不发新问卷。
3. 回想刚才这段时间。注意力 1–6，1 为完全在任务上。脑力疲劳 0–100。至少答一题，情境可留空。选等待 AI 只是自报，不打开 AI。按 Tab 移动，按钮用空格或回车，滑条可用方向键和 Home、End。只有 Submit 保存分值。Skip 跳过，Mute this session 本轮关闭自动提醒。计时和采样继续。
4. 结束后进入 History，点本轮查看 Attention、Mental fatigue 和候选记录。方形为状态问卷，圆形为应用内 AI 等待，菱形为结束评分。虚线只连接未跨过缺答或暂停的过程点。悬停看具体时间和数值。

### 更多评分机会

- **Ask AI** 收到首段后立即显示回复，同时保留未完成问卷 60 秒。请按发送之前的状态作答。关闭、下一次提问、暂停或结束均保留已答题。ratings.csv 的 reply_ms 为首段到达时刻，answered_after_reply 为 1 表示回答晚于首段，为 0 表示早于或同毫秒，缺任一时间则留空。分析时可分层比较。图表仍按请求时刻对齐。
- **Rate now** 在运行时手动打开同一张两题卡。无需摄像头或 AI，Always passive 和本轮静音下也可用。主动评分不计入自动卡额度和连续跳过次数。可用 60 秒，只有提交后才记录分值。
- **Timed ratings** 在首页或浮窗模式设置中按档案选择 Off（默认）、5、10 或 15 分钟。选 Auto 后生效。按工作时长触发，开启当轮从设置完成时起算。可在纯计时使用，独立于眼部开关。跳过忙碌、冷却、静音和接近结束的时段。定时与眼部提示共用额度，不属于随机稳定时段对照。
- 手动与定时来源在 probes.csv 中分别为 manual、periodic，回答在 probe_answers.csv。sessions.csv 中 interval_min 记录开始时设置，中途更改见 events.csv。计算自动卡展示率时请剔除 manual。结束页按不同问卷编号计数，仅统计至少一项有效回答的过程记录。两项各自的最近分值可能来自不同时间。历史图中的三角形为主动自评。

### 两种复现方式

**真机试测**　保持双眼可见正常工作 65 秒。移出画面约 12 秒，保持视频流传输。回来连续有效 3 秒。试填注意力 2、疲劳 0 后提交。停止并导出。无提示时检查设置、相机、最近有效覆盖、剩余时间、已展示次数、候选抑制原因和当前窗口可见性。

**隔离开发测试**　从仓库根目录运行以下命令。端口冲突时可另选端口。

```sh
.venv/bin/python run.py --ema-test --port 8769
```

打开 http://127.0.0.1:8769/ ，选 Timer only 开始 25 分钟。点 Simulate check-in，填 2 和 25，提交。点 +6 min，再模拟一次，填 4 和 65。停止后查看两图，导出 TEST-ONLY 包。这个按钮仅验证表单、时钟、图表和导出，候选不对应真实眼部证据。测试服务器使用独立临时库，退出后清理。正式桌面版和普通网页服务不能调用模拟入口。不要把 TEST-ONLY 或 SIMULATED-EXAMPLE 合并到研究数据。

```sh
.venv/bin/python -m pytest -q tests/test_ema.py tests/test_adaptive.py
```

## 何时询问

| 来源 | 条件 | 处理 |
| --- | --- | --- |
| closure_rise | 档案前 600 秒有效工作数据的闭眼百分比为 B。两个连续非重叠分钟各有效至少 48 秒，闭眼比例均达到 max(15%, B + 10 个百分点)，第二窗结束时有效 | 询问一次，直到完整合格窗口降到阈值以下才解锁。问卷关闭时沿用自动 Refocus。 |
| visibility_return | 开始或恢复工作满 60 秒，最近 30 秒有效至少 24 秒，当前有效。之后连续不可见至少 8 秒，恢复连续有效满 3 秒 | 不依赖个人基线。恢复中再丢失会重计 3 秒。首次丢失到确认超过 120 秒放弃。 |
| blink_rise | 同档案同算法累计 10 个覆盖合格的工作分钟，以每分钟眨眼率中位数 M 为基线。连续两分钟达到 max(1.5M, M + 5)，M 为 0 时停用 | 只记 shadow，不弹、不计额度。 |
| scheduled_control | 默认关闭。仅研究组确定后在 attune/ema.py 开启 CONTROL_SAMPLING 并重新构建。随机第 6–10 个有效工作分钟，要求近一分钟有效至少 48 秒、无同时命中或恢复中的丢失 | 一轮最多一次，错过不补。baseline_ready 表示当时是否已完成基线。 |

以采样时间差计算，单帧最多计 500 毫秒。超过一秒没收到采样就重置连续判断。无效不是闭眼或睁眼。没有键鼠停顿触发。闭眼和恢复同时命中只产生一张卡，保留次要原因。

同档案跨轮共享 5 分钟冷却及每滚动小时 3 次的显示上限。应用内 AI 题目展示后也冷却 5 分钟。忙碌和限流不补发。不可见最多等待 15 秒，确认展示后无操作 15 秒或有操作满 60 秒关闭。连续两次跳过或超时，本轮停止自动问卷。后台网页不能跨应用弹出，桌面版使用现有浮窗。

## 研究导出 v4

保留原五表。按 study_code、session_id、probe_id 关联新增的两表。重复导出按整轮替换。每包的 README.txt 给出字段、单位和选项。

- probes.csv 每候选一行。trigger_ms 为确认时刻，shown_ms 为首次可见确认，closed_ms 为终态时刻。均相对会话起点，包含暂停。A 看 window_start_ms 到 window_end_ms 和两窗有效时长。B 看 loss_start_ms、return_ms 和 trigger_ms。情境来自主动提交。不要把主观回答后的信号当成触发原因。
- probe_answers.csv 每个已展示候选两行。缺答的 value 和 answered_ms 为空。0 是有效疲劳值。ratings.csv 只含应用内 AI 等待问卷。
- 每小时展示数按已展示数除以有效研究工作小时数，并单独报告计时口径。提交率、跳过率和超时率分母用已展示事件数。按来源区分 suppressed、not_shown 和 shadow。另看展示延迟、各情境占比和缺答比例。撤权可另选删除眼部样本，包含候选生理摘要、可见性时间和基线。已经导出的文件需另行管理。

## English fatigue reports

In History, select **View report** to review up to three finished sessions with fatigue ratings from the current profile. Use **Curves** to compare sessions and **Ratings** to see individual scores and their sources. **Chart (PNG)** and **Report (PDF)** export the graph and a printable summary. The interactive view includes a suggestion for a future session. No external model is required.

The horizontal axis counts active work minutes. AI points use request time, and other check-ins use display time. A pause or unanswered question breaks the line. A rating of zero is included. End ratings are marked separately and excluded from check-in averages. Timelines have different lengths, so compare their tick labels. The report only compares halves when each half contains at least two ratings. A suggested break is an experiment for the next session, not evidence that a break improves performance.
