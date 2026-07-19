# 视觉 Agent 用户消息（首步）

任务：{instruction}

当前页面: {url} - {title}
视口尺寸: {viewport} 像素（坐标范围：x=0~{viewport_w}, y=0~{viewport_h}）

## 页面结构（AX 树 + ref + box）:
{page_text}

说明: AX 树中每个元素有 [ref=eN] 引用和 [box=x,y,w,h] 坐标。优先使用 ref 进行操作（如 click + ref='e3'），Playwright 原生 auto-wait + auto-scroll。
请分析截图和页面结构，选择正确的操作目标。
