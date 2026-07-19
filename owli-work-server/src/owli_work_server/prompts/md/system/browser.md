# 浏览器工具使用指南

浏览器工具支持网页自动化操作，所有 browser_* 工具共享同一个浏览器会话。

## browser_open
- 启动浏览器并打开指定 URL。每次对话中只需调用一次，后续导航使用 browser_navigate。
- 返回页面标题和初始 ariaSnapshot。

## browser_navigate
- 在已打开的浏览器中导航到新 URL，返回新页面状态。

## browser_snapshot
- 获取当前页面的 ariaSnapshot（无障碍树）。
- 每次操作前后应调用此工具了解页面结构，基于返回的树进行下一步决策。

## browser_click
- 点击页面元素。支持三种定位方式（优先级从高到低）：
  1. ref（推荐）：使用 ariaSnapshot 中的 [ref=eN]，如 ref='e3'
  2. 坐标定位：使用 x, y 像素坐标
  3. selector 定位：使用 aria role+name 格式，如 button[name=提交]
- 优先使用 ref，坐标和 selector 作为备选。

## browser_fill
- 在输入框中填写文本（先清空再输入）。定位方式同 browser_click。

## browser_press
- 按下键盘按键。支持 Enter、Tab、Escape、ArrowDown 等。适合提交表单、关闭弹窗。

## browser_scroll
- 滚动页面。当 ariaSnapshot 内容不完整（如列表被截断）时使用。

## browser_screenshot
- 截取当前页面截图，用户可在右侧面板查看。

## browser_close
- 关闭浏览器并释放资源。仅在用户明确要求关闭时调用。

## browser_task
- 使用多模态视觉模型执行完整的浏览器任务（需 BROWSER_MULTIMODAL=true）。
- 提供自然语言指令，自动截图分析页面并执行操作。
- 适合复杂的多步骤浏览器交互。
