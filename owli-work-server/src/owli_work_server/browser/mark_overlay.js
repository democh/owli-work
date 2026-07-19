/**
 * mark_overlay.js — Set-of-Marks 编号高亮 overlay
 *
 * 在页面注入固定定位的高亮层，为每个可交互元素绘制带编号的彩色框，
 * 供视觉模型直接引用编号（mark）进行定位，替代坐标估算。
 *
 * Usage:
 *   page.evaluate(js, {action: 'draw', marks: [{mark: 1, bbox: {x,y,width,height}}, ...]})
 *   page.evaluate(js, {action: 'clear'})
 */
(payload) => {
    const OVERLAY_ID = '__som_overlay__';

    // 先移除已有 overlay（幂等）
    const existing = document.getElementById(OVERLAY_ID);
    if (existing) existing.remove();

    if (!payload || payload.action === 'clear') return true;

    const marks = payload.marks || [];
    const overlay = document.createElement('div');
    overlay.id = OVERLAY_ID;
    overlay.style.cssText =
        'position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none;';

    // 固定色板，保证编号可读、可对应
    const palette = [
        '#e6194B', '#3cb44b', '#4363d8', '#f58231', '#911eb4',
        '#42d4f4', '#f032e6', '#bfef45', '#f59331', '#469990',
        '#dcbeff', '#9A6324', '#800000', '#808000', '#000075',
    ];

    for (const m of marks) {
        const b = m.bbox || {};
        if (b.width == null || b.height == null) continue;
        const color = palette[(m.mark - 1) % palette.length];

        // 边框高亮
        const box = document.createElement('div');
        box.style.cssText =
            'position:fixed;left:' + b.x + 'px;top:' + b.y + 'px;' +
            'width:' + b.width + 'px;height:' + b.height + 'px;' +
            'border:2px solid ' + color + ';box-sizing:border-box;' +
            'background:' + color + '18;pointer-events:none;';

        // 编号角标
        const label = document.createElement('div');
        label.textContent = String(m.mark);
        label.style.cssText =
            'position:fixed;left:' + b.x + 'px;top:' + Math.max(0, b.y - 16) + 'px;' +
            'background:' + color + ';color:#fff;font:bold 12px/14px sans-serif;' +
            'padding:0 4px;border-radius:3px;pointer-events:none;white-space:nowrap;';

        overlay.appendChild(box);
        overlay.appendChild(label);
    }

    (document.body || document.documentElement).appendChild(overlay);
    return true;
}
