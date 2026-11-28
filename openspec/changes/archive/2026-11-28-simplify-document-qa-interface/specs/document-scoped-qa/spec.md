# Spec Delta

## MODIFIED Requirements

### Requirement: Resolve comparison intent visibly

网页 SHALL 自动识别普通问答或逐文档比较，并以只读状态显示系统判定的问答方式。网页 SHALL 移除手动选择问答方式的控件。无法确定用户是否希望逐文档比较时，系统 SHALL 请求用户在问题中明确意图。直接调用问答 API 时，显式提供的 `qa` 或 `compare` 方式 SHALL 继续优先于自动判断。

#### Scenario: Natural-language comparison
- **WHEN** 用户问「这几份的等待期分别多久」或 `Compare the waiting periods of these policies`
- **THEN** 系统对所选文档执行逐份比较，并在网页上显示该方式

#### Scenario: Ordinary clause question
- **WHEN** 用户在选定文档范围后询问某项条款或术语，且没有要求逐份比较
- **THEN** 系统执行普通问答，并在网页上显示该方式

#### Scenario: Ambiguous intent
- **WHEN** 用户在选中多份文档后提问，且系统无法判断用户是想了解条款还是逐份比较
- **THEN** 系统返回与本轮回答语言一致的澄清，提示用户用文字表明意图，例如「分别比较这两份保单的等待期」
- **AND** 网页使用当前界面语言展示澄清状态，用户可以在同一个输入框重新提问

#### Scenario: Manual override
- **WHEN** 直接调用问答 API 并明确指定普通问答或逐文档比较
- **THEN** 使用调用方指定的方式，自动识别不会覆盖该选择
