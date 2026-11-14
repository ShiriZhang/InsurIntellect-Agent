# DeepSeek 与百万上下文预算：运行诊断

日期：2026-11-10。用户将生成模型改为 `deepseek-flash` 后，要求把本地上下文预算改为 1,000,000 并重新诊断两个失败类别。

## 修改与复现

只修改本地 `.env` 的 `GENERATION_CONTEXT_TOKENS=1000000`，不打印或提交密钥。
DeepSeek 模型及凭据由用户配置；新进程验证模型为 deepseek-flash 且配置完整。
保留原输出上限 1000、问题、检索参数和本地 embedding profile。Docker Compose 增加上下文环境变量透传，默认值仍为通用的 8192；用户本地值会覆盖它。已运行的旧进程需要重启才能加载新的 dotenv 设置。

反馈命令 `python temp/repro_deepseek_config.py`：修改前明确失败
`context budget is 8192, expected 1000000`，修改后通过。
配置检查最初脚本缺少项目路径导致 import 失败，已先纠正路径再取得上述真实配置失败信号；未将 import 失败当作预算复现。

两种传输的隔离临时库回归，在同一入库/查询模型指纹和同一组较长中文条款下验证：8192 返回预算澄清，1,000,000 允许进入生成。初版测试只改变查询替身输入上限导致入库/查询指纹不同；已统一替身设置以排除这个干扰，最终两个测试通过。这是本地预算路径验证，不是供应商百万长度压力测试。

## 排序假设与区分探针

1. 原 8192 本地预算造成 13 题预先中止：只提高预算，应不再出现预算澄清。
2. Groq 限流与随后熔断造成一批不可用：用户更换 DeepSeek 后观察逐次实际 SDK 调用与安全错误码，不能从总终态猜测 429。
3. 原 1000 输出上限被推理耗尽：API 会开始返回推理但以 length 结束，正文为空或不完整；只提高输出上限应改善。
4. 接口兼容或超时：应产生独立的配置/连接/超时错误，与 length 可分辨。

先以公开短句预检真实 DeepSeek，返回 available，1.62 秒。三题代表复测中原预算题与原不可用英文题返回正文，但其中一份正文 length 截断，另一题 length 且没有正文。由此将生成故障缩小到单题的真实流式调用。

## 40 题重放的实际结果

复用我们先前创建的专用临时库，检查其受控临时路径、六份文档的哈希与 ready/未删除状态，保持 embedding/profile 不变，不重建或删除索引；仅追加独立诊断会话历史。使用真实缓存 embedding 和真实 DeepSeek。没有向模型发送参考答案。

`python -m scripts.diagnose_qa_runtime --all --report temp/deepseek-diagnosis-40.json`

| 观察 | 数量 |
| --- | ---: |
| 实际 SDK 请求，全部开始响应 | 40 |
| 本地预算澄清 | 0 |
| SDK 层请求错误、rate_limit、circuit_open、timeout | 0 |
| stop 正常结束 | 15 |
| length，有正文但被截断 | 8 |
| length，无有效正文，映射为 invalid_response | 17 |

现有 API 终态为 23 answer + 17 llm_unavailable；其中 8 个 answer 实际已截断，**不能将 23 都计为完整回答**。此前 13 个预算终态全部消失，但其中 7 题又遇到空正文问题；此前 27 个不可用终态中仍有 10 题空正文。说明本地预算放行与生成完整性是不同环节。

本轮未观察限流，不能推出 DeepSeek 永远不限流。该试验窗口另有少量单题输出预算对照请求；不是最大吞吐或平台容量测试。

## 同一输入的单变量对照

同一道中文等待期题，模型、问题、证据、温度固定，直接 SDK 路径：

- 1000 输出预算重复 3 次，均 length、无正文、invalid_response。
- 4096 输出预算重复 3 次，均 stop、有正文。

完整应用严格反馈命令：

```sh
python -m scripts.diagnose_qa_runtime --case-id acc.zh.medical.waiting.zh --repeat 3 --require-complete --report temp/deepseek-repro-1000.json
python -m scripts.diagnose_qa_runtime --case-id acc.zh.medical.waiting.zh --repeat 3 --require-complete --output-budget 4096 --report temp/deepseek-repro-4096.json
```

第一条退出 1：1 次 stop、1 次有正文但 length、1 次无正文且 length。
第二条退出 0：3 次均有正文且 stop。`--output-budget` 仅覆盖诊断进程，不写 `.env`。
另一个较简单英文题在 1000 和 4096 下各两次均 stop，说明短预算不会使每次请求都失败；生成长度有波动，不能据一次成功否定问题。

上述复现经过最小化后只需同一题、同一证据及可变输出上限，无需重新上传六份文档。

## 结论、剩余问题与验证边界

- 用户要求的百万本地预算已生效，本轮 40 题未再被预算拦截。
- DeepSeek 已接受全部 40 次请求，本轮原来的限流/熔断模式未重现。
- 当前生成不可用的具体原因是 1000 输出预算耗尽而没有有效正文。
- 另发现现有生成层把有正文但 length 截断的流仍标为 answer；诊断脚本严格检查 stop，避免冒称完整。
- 建议下一步提高实际输出预算（4096 已通过单题三次对照）并修正截断状态处理；本次未擅自修改 `.env` 的输出设置或据此宣称修复完成。

119 项范围/生成生命周期/运行诊断离线回归通过，6 项项目配置检查通过，Ruff critical rules 和 diff whitespace 检查通过。无临时调试日志进入业务代码。诊断仪表只包装真实 SDK，记录安全错误码、结束原因、时间与字符数；不记录密钥、完整地址、供应商异常正文或隐藏推理内容。

原 40 题已暴露，本轮仅用于故障对照；未逐题评估事实、条件和引用正确性，不作为新的独立验收。第 10 批 10.2–10.4 仍未完成，未 commit/push 整批。

结果：[40 题诊断记录](../evaluation/runs/deepseek-1m-runtime-diagnosis.json) · [输出预算对照](../evaluation/runs/deepseek-output-budget-controls.json)
