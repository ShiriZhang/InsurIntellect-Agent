# DeepSeek 384K 输出预算诊断

日期：2026-11-10。按用户要求将本地 `.env` 中 `OPENAI_MAX_TOKENS` 从 1000 改为 **393216**，上下文预算保持 **1000000**，模型保持 **deepseek-flash**。

DeepSeek 官方 Chat Completions 文档明确 384K 为 393216，而非384000：
https://api-docs.deepseek.com/api/create-chat-completion/

只修改输出预算；未改变温度、检索范围/片段数、embedding/profile、证据、问题、提示词或90秒超时。Docker Compose增加OPENAI_MAX_TOKENS透传，解析后的本地上下文/输出值为1000000/393216。通用默认值仍为1000，用户本地设置覆盖它；已启动的旧进程需重启才能加载新值。

## 红色反馈与排序假设

修改前明确运行配置断言，输出：`AssertionError: output budget 1000, expected 393216`。
此前同一题的完整应用严格反馈命令在1000预算下退出1，暴露空正文和length截断；同一证据、模型及问题保持不变，已将故障缩小至输出预算一个变量，故本轮不重复初次故障定位和六份PDF入库。

1. 输出空间过小导致推理耗尽预算：提高输出上限后，length/无正文应消失。
2. 较长生成可能触发原90秒超时：保持超时不变，记录timeout而不猜测为限流。
3. 最大值可能被接口拒绝或触发服务限制：逐次包装真实SDK，记录参数、错误码及stream结束原因。

## 原40题反馈命令

```sh
python -m scripts.diagnose_qa_runtime --all --require-complete --report temp/deepseek-384k-diagnosis.json
```

使用之前专用临时库的六份正式PDF已发布索引，先核对文件身份和ready/未删除状态，未删除资料或改写源文件。每题使用独立会话，不把旧答案作为新证据。调用真实缓存embedding和实际DeepSeek服务，记录安全元数据，不记录密钥、供应商异常正文或隐藏推理内容。

**该命令退出0**，40条流均有正文、均以stop结束，严格运行判定operational_pass=true。实际40次SDK请求均发送max_tokens=393216并开始响应，没有重试或请求层错误。

| 同一批40题的观察 | 输出1000（前次） | 输出393216（本次） |
| --- | ---: | ---: |
| 正常stop结束 | 15 | 40 |
| 有正文但length截断 | 8 | 0 |
| length且无有效正文 | 17 | 0 |
| 本地上下文预算拦截 | 0 | 0 |
| 已观察到的API限流/熔断/超时 | 0 | 0 |

这支持“原1000输出预算被推理消耗，导致空正文或截断”的假设。本轮模型提前正常结束；393216是允许上限，并非强制生成该长度，也未进行384K实际输出压力测试。本轮未观察服务限制，不代表以后永不限流。

## 验证和边界

- 125项相关无网络回归通过，涵盖预算放行、生成生命周期、诊断与Docker配置。
- Ruff critical rules与git diff --check通过。
- 未增加业务代码调试日志，诊断仪表保存在明确命名的诊断脚本中。
- 此次为已暴露40题的运行故障对照，不是新的独立质量验收；没有逐项评估事实、条件及引用正确性。quality_acceptance_pass保持false，第10批10.2–10.4未勾选。
- 生成层对length截断仍缺少完整性终态处理；本轮虽未触发，诊断脚本仍严格检查stop，未把有正文的截断算完整成功。
- 未commit/push整批，因为原始独立质量与交互/容量验收仍未完成。

[本次实际记录](../evaluation/runs/deepseek-384k-runtime-diagnosis.json) · [前次1000预算记录](../evaluation/runs/deepseek-1m-runtime-diagnosis.json)
