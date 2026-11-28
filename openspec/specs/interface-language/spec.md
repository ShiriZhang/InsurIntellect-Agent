# interface-language Specification

## Purpose

让用户以英文或简体中文操作保险条款问答网页。界面语言覆盖从文档入库到查看引用的页面操作，并在保留问答语言、会话和原文证据的情况下随时切换。

## Requirements

### Requirement: Select the interface language from the toolbar

主页 SHALL 在顶部工具栏右侧提供语言下拉菜单，显示当前语言，以 `English` 和 `中文` 作为两项选项名称。控件在两种界面语言下均 SHALL 支持键盘操作并提供对应语言的可访问名称。

#### Scenario: Find and operate the selector in either language
- **WHEN** 用户在英文或中文页面中使用鼠标或键盘打开语言菜单
- **THEN** 两个选项均可识别和选择，控件显示当前语言，切换后仍能通过键盘切回

### Requirement: Default to English and remember the browser preference

主页 SHALL 在没有有效语言偏好时以英文呈现，并在同一浏览器的后续访问中恢复最近一次可读取的选择。

#### Scenario: Open the page for the first time
- **WHEN** 浏览器没有有效偏好，即使浏览器首选语言为中文
- **THEN** 初始可见应用文案及随后加载的初始状态均为英文，页面标题和文档语言声明对应英文

#### Scenario: Restore a manual choice
- **WHEN** 用户选中文并刷新或随后在同一浏览器重新打开主页
- **THEN** 页面恢复简体中文，控件、标题和文档语言声明与当前语言一致
- **AND** 用户改回英文后，再次打开时恢复英文

#### Scenario: Handle invalid or unavailable preference storage
- **WHEN** 已存偏好无法读取或无效，或者浏览器拒绝写入偏好
- **THEN** 无法恢复有效偏好时默认英文，用户仍能在当前页面选择任一语言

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

### Requirement: Preserve page and request state while switching

界面语言切换 SHALL 在当前页面完成，并保留草稿、文档选择、问答设置、会话、当前引用及 PDF 页。进行中的问答 SHALL 继续使用提交时的请求设置。

#### Scenario: Switch while editing a draft or inspecting a citation
- **WHEN** 页面已有未提交的草稿、所选文档以及指向 PDF 原页的有效引用
- **THEN** 切换更新界面文案，页面无需重新加载，草稿、文档范围、会话、当前引用和 PDF 页保持原样

#### Scenario: Switch while a streamed answer is arriving
- **WHEN** 用户在流式回答进行中切换界面语言
- **THEN** 同一请求继续，已到达和后续正文使用该次请求的回答语言，进度、控件和引用标签使用最新的界面语言
- **AND** 切换本身不会新增问答请求、结束回答或改变已有会话范围
