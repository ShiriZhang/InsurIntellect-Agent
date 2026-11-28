# Spec Delta

## MODIFIED Requirements

### Requirement: Localize application text in the selected language

主页面 SHALL 使用当前界面语言呈现应用控制的静态和动态文字。切换 SHALL 即时更新现有显示，随后出现的应用文案也 SHALL 使用切换后的语言。

#### Scenario: Switch the interface with rendered content
- **WHEN** 用户在显示文档、PDF、问答和引用卡时切换语言
- **THEN** 页面标题、按钮、控件选项、占位文字、提示、页码标签、角色及引用标签、免责声明、工具提示和可访问性标签即时更新

#### Scenario: Switch the language of the single PDF upload button
- **WHEN** 用户在英文和简体中文之间切换界面语言
- **THEN** 同一个上传按钮在英文界面显示 `Upload PDF`，在简体中文界面显示 `上传 PDF`，可访问名称随之更新，始终只有一个可见的上传入口

#### Scenario: Display upload, deletion and query errors
- **WHEN** 发生页面加载、上传、解析、删除、容量提示或问答操作错误，或用户切换时这些界面提示已经可见
- **THEN** 已知原因以当前语言呈现并保留相关文件、页码或限制数值，未知原因显示当前语言的通用提示
- **AND** 应用界面不直接显示未翻译的后台诊断字符串

#### Scenario: Use a translated example prompt
- **WHEN** 用户点击在当前界面语言下显示的示例问题
- **THEN** 输入框填入该示例当前可见的问法并可编辑，点击示例本身不会提交问答
- **AND** 用户可在满足现有文档范围要求后手动发送

### Requirement: Keep interface language independent of question and answer content

网页 SHALL 依据本轮问题自动解析回答语言，并移除回答语言选择控件。问题中的明确语言要求优先，其次跟随问题主体语言。主体语言无法判定时使用现有的中文回退。界面语言 SHALL 独立于上述解析。用户的提问、回答及问答终态正文 SHALL 按各自原有语言显示。文档文件名、PDF 内容和原文摘录 SHALL 保留来源文字。

#### Scenario: Ask for an answer in a different language
- **WHEN** 用户输入「等待期多久？请用英文回答」，或在英文提问中明确要求用中文作答
- **THEN** 问答正文使用问题中明确指定的语言，界面控件和引用标签使用界面语言，引用摘录使用来源原文

#### Scenario: Leave answer language on Follow question
- **WHEN** 用户在英文界面用中文提问，或在中文界面用英文提问，并且没有显式语言要求
- **THEN** 问答正文跟随当轮问题的主体语言，界面语言和文档语言均不参与解析

#### Scenario: Preserve existing chat and evidence content
- **WHEN** 用户在看到既有问题、回答或后端拒答正文及原文引用后切换界面语言
- **THEN** 消息标签和引用卡操作文案更新，既有正文、引用编号、摘录、文件名和 PDF 内容仍保持原样
