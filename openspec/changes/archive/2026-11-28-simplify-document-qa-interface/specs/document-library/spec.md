# Spec Delta

## ADDED Requirements

### Requirement: Provide one PDF upload entry point in the document library

主页左栏的文档库 SHALL 提供一个可见、可通过键盘操作的 PDF 上传按钮。该按钮 SHALL 打开现有支持多选的 PDF 文件选择器，页面 SHALL 仅提供这一个可见的 PDF 上传入口。

#### Scenario: Choose one or multiple files from the same button
- **WHEN** 用户使用鼠标或键盘激活上传按钮
- **THEN** 打开一个支持选择一份或多份 PDF 的文件选择器，并沿用原有上传状态和校验反馈

#### Scenario: Cancel the file chooser
- **WHEN** 用户关闭文件选择器且未选中文件
- **THEN** 文档库保持当前文件与勾选状态，页面不提交上传请求

### Requirement: Remove completed deletions from the browser document list

左栏文档列表 SHALL 显示后台清理中的文档及其当前阶段，并为清理失败的文档提供重试操作。系统确认清理完成后，网页 SHALL 自动移除对应文档行。删除中的文档仍适用现有的查询和预览限制。

#### Scenario: Cleanup continues after the delete request is accepted
- **WHEN** 删除请求已被接受且后台仍在清理
- **THEN** 左栏仍显示该文档及删除阶段，该文档不可勾选或预览，并从当前查询范围清除

#### Scenario: Cleanup fails and can be retried
- **WHEN** 后台报告该文档的删除清理失败
- **THEN** 左栏显示失败原因和重试操作，重试期间继续显示进度，直到清理完成

#### Scenario: Completed cleanup removes the row
- **WHEN** 后台在删除请求中立即完成清理，或随后在文档列表刷新时报告清理完成
- **THEN** 对应文档行在当前页面自动消失，刷新页面后仍不可见，其他可用文档及其勾选状态保留
- **AND** 如果文档库没有其他可显示文档，左栏显示空库提示

#### Scenario: Old answers still identify a deleted source
- **WHEN** 已完成清理的文档出现在已有答案的引用中
- **THEN** 保留已有答案正文和「来源已删除」标记，该引用不再提供原文摘录或可打开的 PDF
