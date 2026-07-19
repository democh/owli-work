/**
 * extract_elements.js — 全量可交互元素提取
 *
 * 覆盖框架：
 *   React / Next.js / Remix
 *   Vue 2 / Vue 3 / Nuxt
 *   Angular / Angular Material
 *   Svelte / SvelteKit
 *   SolidJS / Qwik / Astro
 *   Lit / Web Components
 *   Preact
 *   HTMX / Alpine.js / Stimulus(Hotwire) / Ember
 *
 * 核心策略：
 *   Phase 1 — querySelectorAll 语义化元素（快速命中）
 *   Phase 2 — TreeWalker 检测 cursor:pointer + 框架事件（SPA 非语义元素）
 *   Phase 3 — Shadow DOM 递归（Web Components / Lit / React Portal）
 *   Phase 4 — 同源 iframe
 *
 * Usage: page.evaluate(js_source, maxCount)
 */
(maxCount) => {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const results = [];
    const seenElements = new WeakSet();
    const seenRects = new Set();

    // ═══════════════════════════════════════════════════════
    //  1. 全量 CSS 选择器
    // ═══════════════════════════════════════════════════════
    const INTERACTIVE_SELECTOR = [
        // ── 原生交互 ──
        'a[href]', 'button', 'input:not([type="hidden"])', 'textarea', 'select',
        'summary', 'details[open]', 'label[for]',
        // ── ARIA 角色 ──
        '[role="button"]', '[role="link"]', '[role="tab"]', '[role="tabpanel"]',
        '[role="menu"]', '[role="menuitem"]', '[role="menuitemcheckbox"]',
        '[role="menuitemradio"]', '[role="checkbox"]', '[role="radio"]',
        '[role="switch"]', '[role="combobox"]', '[role="listbox"]', '[role="option"]',
        '[role="textbox"]', '[role="searchbox"]', '[role="slider"]',
        '[role="spinbutton"]', '[role="treeitem"]', '[role="dialog"]',
        '[role="alertdialog"]', '[role="tooltip"]', '[role="grid"]',
        '[role="gridcell"]', '[role="row"]', '[role="columnheader"]',
        '[role="toolbar"]', '[role="navigation"]', '[role="scrollbar"]',
        '[role="separator"]', '[role="status"]', '[role="banner"]',
        '[role="complementary"]', '[role="main"]', '[role="feed"]',
        '[role="article"]', '[role="region"]', '[role="application"]',
        '[role="document"]', '[role="presentation"]', '[role="none"]',
        // ── 内联事件 ──
        '[onclick]', '[ondblclick]', '[onmousedown]', '[onmouseup]',
        '[ontouchstart]', '[ontouchend]', '[onchange]', '[oninput]',
        '[onfocus]', '[onblur]', '[onkeydown]', '[onkeyup]',
        '[onpointerdown]', '[onpointerup]', '[oncontextmenu]',
        // ── 可聚焦 ──
        '[tabindex]:not([tabindex="-1"])',
        '[contenteditable="true"]', '[contenteditable=""]',
        '[draggable="true"]',
        // ── 媒体 ──
        'video[controls]', 'audio[controls]',
        // ── HTMX ──
        '[hx-get]', '[hx-post]', '[hx-put]', '[hx-patch]', '[hx-delete]',
        '[hx-trigger]', '[hx-swap]',
        // ── Alpine.js ──
        '[x-data]', '[x-on\\:click]', '[x-on\\:submit]',
        '[\\@click]', '[\\@submit]', '[\\@keydown]', '[\\@change]',
        // ── Stimulus / Hotwire ──
        '[data-controller]', '[data-action]',
        // ── Angular ──
        '[ng-click]', '[ng-submit]', '[ng-change]',
        // ── Ember ──
        '[data-ember-action]',
        // ── Astro ──
        '[data-astro-transition]',
        // ── 自定义元素（Web Components） ──
        '[is]',
    ].join(', ');

    // ═══════════════════════════════════════════════════════
    //  2. 辅助函数
    // ═══════════════════════════════════════════════════════

    /** 元素是否可见 */
    function isVisible(el) {
        if (el.offsetParent === null &&
            el.tagName !== 'BODY' && el.tagName !== 'HTML') {
            // fixed/sticky/SVG 没有 offsetParent 但仍可见
            const s = window.getComputedStyle(el);
            if (s.position !== 'fixed' && s.position !== 'sticky') return false;
        }
        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') return false;
        if (parseFloat(style.opacity) === 0 && style.cursor !== 'pointer') return false;
        const rect = el.getBoundingClientRect();
        if (rect.width < 2 || rect.height < 2) return false;
        if (rect.bottom < -50 || rect.top > vh + 500 ||
            rect.right < -50 || rect.left > vw + 200) return false;
        return true;
    }

    /** 元素是否完全在视口内 */
    function isInViewport(rect) {
        return rect.top >= 0 && rect.bottom <= vh &&
               rect.left >= 0 && rect.right <= vw;
    }

    /**
     * 检测框架级事件绑定
     * 遍历元素自身 key 识别各框架的内部事件标记
     */
    function hasFrameworkEvents(el) {
        const keys = Object.keys(el);
        for (let i = 0; i < keys.length; i++) {
            const key = keys[i];

            // ── React / Next.js / Remix ──
            // __reactProps$xxxxx 存储 onClick / onChange 等
            if (key.startsWith('__reactProps$')) {
                const p = el[key];
                if (p && (p.onClick || p.onMouseDown || p.onTouchStart ||
                    p.onChange || p.onInput || p.onFocus || p.onKeyDown ||
                    p.onPointerDown || p.onPointerUp || p.onDoubleClick ||
                    p.onContextMenu || p.onSubmit || p.onDragStart)) return true;
            }
            // __reactFiber$ / __reactInternalInstance$ 表示 React 管理的节点
            if (key.startsWith('__reactFiber$') ||
                key.startsWith('__reactInternalInstance$')) return true;

            // ── Vue 3 ──
            // _vei = Vue Event Interface  { click: handler, input: handler }
            if (key === '_vei') {
                const evi = el._vei;
                if (evi && typeof evi === 'object') {
                    const evKeys = Object.keys(evi);
                    for (let j = 0; j < evKeys.length; j++) {
                        if (['click', 'mousedown', 'touchstart', 'change', 'input',
                            'focus', 'keydown', 'pointerdown', 'submit', 'dblclick',
                            'contextmenu', 'dragstart', 'keyup', 'blur',
                            ].includes(evKeys[j])) return true;
                    }
                }
            }
            // __vueParentComponent / __vue_app__ 标记
            if (key === '__vueParentComponent' || key === '__vue_app__') return true;

            // ── Vue 2 ──
            if (key === '__vue__') return true;
            // _events (Vue 2 内部事件对象)
            if (key === '_events' && el._events && typeof el._events === 'object') {
                if (Object.keys(el._events).length > 0) return true;
            }

            // ── Angular ──
            if (key.startsWith('__ng')) return true;

            // ── SolidJS ──
            // $$ 开头为 Solid 内部委托标记
            if (key === '$$owner' || key === '$$context') return true;
            // SolidJS 使用 _$delegate 做事件委托
            if (key === '_$delegate') return true;

            // ── Qwik ──
            // q:key / q:slot / _qc 为 Qwik 内部属性
            if (key === '_qc' || key === '_qNotifyResume' || key === '_qRuntimeInlined') return true;

            // ── Preact ──
            // __k = VNode, __H = hooks state
            if (key === '__k' || key === '__H' || key === '__e') return true;

            // ── Lit / Web Components ──
            // _$litProps$ / _$litPart$ 为 Lit 内部
            if (key.startsWith('_$lit')) return true;
        }

        // ── 框架 attribute 形式 ──
        // Qwik: q:slot, q:key, q:visible
        if (el.hasAttribute('q:slot') || el.hasAttribute('q:key') ||
            el.hasAttribute('q:visible') || el.hasAttribute('q:action')) return true;
        // Astro: data-astro-*
        if (el.hasAttribute('data-astro-cid')) return true;
        // Ember: ember-action
        if (el.hasAttribute('data-ember-action')) return true;
        // Stimulus
        if (el.hasAttribute('data-controller') || el.hasAttribute('data-action') ||
            el.hasAttribute('data-target')) return true;
        // HTMX
        if (el.hasAttribute('hx-get') || el.hasAttribute('hx-post') ||
            el.hasAttribute('hx-put') || el.hasAttribute('hx-patch') ||
            el.hasAttribute('hx-delete') || el.hasAttribute('hx-trigger')) return true;
        // Alpine.js
        if (el.hasAttribute('@click') || el.hasAttribute('@submit') ||
            el.hasAttribute('@keydown') || el.hasAttribute('@change') ||
            el.hasAttribute('x-on:click') || el.hasAttribute('x-on:submit') ||
            el.hasAttribute('x-data')) return true;
        // Angular template binding  (click)="..." / (submit)="..."
        if (el.hasAttribute('ng-click') || el.hasAttribute('ng-submit') ||
            el.hasAttribute('ng-reflect-click')) return true;
        // Svelte event forwarding marker
        if (el.hasAttribute('data-svelte-h')) return true;

        return false;
    }

    /** 原生内联事件 */
    function hasNativeEvents(el) {
        const attrs = el.attributes;
        for (let i = 0; i < attrs.length; i++) {
            const name = attrs[i].name;
            if (name.startsWith('on') && name.length > 2) return true;
        }
        return false;
    }

    /** 元素可读名称 */
    function getElementName(el) {
        return (
            el.getAttribute('aria-label') ||
            (el.getAttribute('aria-labelledby')
                ? _getTextById(el.getAttribute('aria-labelledby')) : '') ||
            el.getAttribute('title') ||
            el.getAttribute('alt') ||
            el.getAttribute('placeholder') ||
            el.getAttribute('data-label') ||
            el.getAttribute('data-tooltip') ||
            el.getAttribute('data-tip') ||
            el.getAttribute('name') ||
            _getVisibleText(el).substring(0, 80) ||
            ''
        );
    }

    function _getTextById(id) {
        if (!id) return '';
        const ref = document.getElementById(id.trim().split(/\s+/)[0]);
        return ref ? _getVisibleText(ref).substring(0, 80) : '';
    }

    function _getVisibleText(el) {
        let t = (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ');
        if (t.length > 120) t = t.substring(0, 120) + '...';
        return t;
    }

    /** 元素角色 */
    function getElementRole(el, tag) {
        const r = el.getAttribute('role');
        if (r) return r;
        const map = {
            'a': 'link', 'button': 'button',
            'input': el.type || 'textbox',
            'textarea': 'textbox', 'select': 'listbox', 'option': 'option',
            'summary': 'button', 'details': 'group',
            'nav': 'navigation', 'dialog': 'dialog', 'menu': 'menu',
            'ul': 'list', 'ol': 'list', 'li': 'listitem',
            'h1': 'heading', 'h2': 'heading', 'h3': 'heading',
            'h4': 'heading', 'h5': 'heading', 'h6': 'heading',
            'img': 'img', 'svg': 'img', 'table': 'table',
            'progress': 'progressbar', 'meter': 'meter',
        };
        return map[tag] || '';
    }

    /** CSS selector（用于 fallback 定位） */
    function buildSelector(el, tag) {
        // id 最优先
        if (el.id) {
            try { return '#' + CSS.escape(el.id); } catch (_) { return '#' + el.id; }
        }
        // 测试属性
        const tid = el.getAttribute('data-testid');
        if (tid) return '[data-testid="' + tid + '"]';
        const cy = el.getAttribute('data-cy');
        if (cy) return '[data-cy="' + cy + '"]';
        const eid = el.getAttribute('data-e2e');
        if (eid) return '[data-e2e="' + eid + '"]';
        // tag + class（过滤框架内部 class）
        let sel = tag;
        if (el.className && typeof el.className === 'string') {
            const cls = el.className.trim().split(/\s+/)
                .filter(c =>
                    c.length < 40 &&
                    !c.startsWith('svelte-') &&
                    !c.startsWith('ng-') &&
                    !c.startsWith('css-') &&    // emotion/styled-components hash
                    !c.startsWith('sc-') &&     // styled-components
                    !c.startsWith('_') &&       // CSS modules hash
                    !c.startsWith('jsx-') &&    // Next.js styled-jsx
                    !c.startsWith('astro-')     // Astro scoped styles
                )
                .slice(0, 2).join('.');
            if (cls) sel = tag + '.' + cls;
        }
        // nth-of-type 唯一性
        const parent = el.parentElement;
        if (parent) {
            try {
                const siblings = parent.querySelectorAll(':scope > ' + tag);
                if (siblings.length > 1) {
                    const idx = Array.from(siblings).indexOf(el) + 1;
                    sel = tag + ':nth-of-type(' + idx + ')';
                }
            } catch (_) { /* ignore complex selectors */ }
        }
        return sel;
    }

    /** 位置去重 key（5px 精度） */
    function _posKey(rect) {
        return Math.round(rect.x / 5) + '_' +
            Math.round(rect.y / 5) + '_' +
            Math.round(rect.width / 5) + '_' +
            Math.round(rect.height / 5);
    }

    // ═══════════════════════════════════════════════════════
    //  3. 提取函数（支持 Shadow DOM 递归）
    // ═══════════════════════════════════════════════════════

    function extractFrom(root, depth) {
        if (depth > 5 || results.length >= maxCount) return;

        // ── Phase 1: querySelectorAll ──
        let elements;
        try { elements = root.querySelectorAll(INTERACTIVE_SELECTOR); }
        catch (_) { return; }

        for (const el of elements) {
            if (results.length >= maxCount) break;
            if (seenElements.has(el)) continue;
            if (!isVisible(el)) continue;
            const rect = el.getBoundingClientRect();
            const pk = _posKey(rect);
            if (seenRects.has(pk)) continue;
            seenElements.add(el);
            seenRects.add(pk);
            _pushElement(el, rect);
        }

        // ── Phase 2: TreeWalker 检测 cursor:pointer / 框架事件 ──
        const walker = root.createTreeWalker
            ? root.createTreeWalker(root, NodeFilter.SHOW_ELEMENT)
            : null;
        if (walker) {
            let node;
            while ((node = walker.nextNode()) && results.length < maxCount) {
                if (seenElements.has(node)) continue;

                let isPointer = false;
                try {
                    isPointer = window.getComputedStyle(node).cursor === 'pointer';
                } catch (_) { /* skip */ }

                const hasFramework = !isPointer && hasFrameworkEvents(node);
                const hasNative = !isPointer && !hasFramework && hasNativeEvents(node);

                if (!isPointer && !hasFramework && !hasNative) continue;
                if (!isVisible(node)) continue;

                const rect = node.getBoundingClientRect();
                const pk = _posKey(rect);
                if (seenRects.has(pk)) continue;
                seenElements.add(node);
                seenRects.add(pk);
                _pushElement(node, rect);
            }
        }

        // ── Phase 3: Shadow DOM 递归 ──
        if (root.querySelectorAll) {
            const all = root.querySelectorAll('*');
            for (const el of all) {
                if (results.length >= maxCount) break;
                if (el.shadowRoot) extractFrom(el.shadowRoot, depth + 1);
            }
        }
    }

    function _pushElement(el, rect) {
        const tag = el.tagName.toLowerCase();
        const role = getElementRole(el, tag);
        const name = getElementName(el);
        const text = _getVisibleText(el);
        const style = window.getComputedStyle(el);

        // 属性
        const href = el.getAttribute('href') || '';
        const value = el.value != null ? String(el.value) : '';
        const type = el.type || el.getAttribute('type') || '';
        const placeholder = el.getAttribute('placeholder') || '';
        const checked = el.checked || false;
        const disabled = el.disabled || el.hasAttribute('disabled') || false;
        const readonly = el.hasAttribute('readonly') || false;
        const ariaExpanded = el.getAttribute('aria-expanded') || '';
        const ariaChecked = el.getAttribute('aria-checked') || '';
        const ariaSelected = el.getAttribute('aria-selected') || '';
        const ariaPressed = el.getAttribute('aria-pressed') || '';

        // 交互来源标记
        const cursorPointer = style.cursor === 'pointer';
        const hasEvents = hasNativeEvents(el) || hasFrameworkEvents(el);

        // 中心点
        const cx = Math.round(rect.x + rect.width / 2);
        const cy = Math.round(rect.y + rect.height / 2);

        results.push({
            index: results.length,
            tag,
            role,
            name,
            text,
            placeholder,
            href: href.length > 200 ? href.substring(0, 200) + '...' : href,
            value: value.length > 100 ? value.substring(0, 100) + '...' : value,
            type,
            checked,
            disabled,
            readonly,
            ariaExpanded: ariaExpanded || undefined,
            ariaChecked: ariaChecked || undefined,
            ariaSelected: ariaSelected || undefined,
            ariaPressed: ariaPressed || undefined,
            selector: buildSelector(el, tag),
            interactive: cursorPointer || hasEvents,
            center: { x: cx, y: cy },
            bbox: {
                x: Math.round(rect.x),
                y: Math.round(rect.y),
                width: Math.round(rect.width),
                height: Math.round(rect.height),
            },
        });
    }

    // ═══════════════════════════════════════════════════════
    //  4. 执行
    // ═══════════════════════════════════════════════════════
    extractFrom(document, 0);

    // 同源 iframe
    try {
        const iframes = document.querySelectorAll('iframe');
        for (const iframe of iframes) {
            if (results.length >= maxCount) break;
            try {
                const doc = iframe.contentDocument || iframe.contentWindow.document;
                if (doc && doc.body) extractFrom(doc, 1);
            } catch (_) { /* cross-origin */ }
        }
    } catch (_) { /* iframe access denied */ }

    // ═══════════════════════════════════════════════════════
    //  5. 嵌套去重 + 排序
    // ═══════════════════════════════════════════════════════
    const filtered = results.filter((el, i) => {
        for (let j = 0; j < results.length; j++) {
            if (i === j) continue;
            const other = results[j];
            if (other.bbox.x >= el.bbox.x && other.bbox.y >= el.bbox.y &&
                other.bbox.x + other.bbox.width <= el.bbox.x + el.bbox.width &&
                other.bbox.y + other.bbox.height <= el.bbox.y + el.bbox.height) {
                const a1 = el.bbox.width * el.bbox.height;
                const a2 = other.bbox.width * other.bbox.height;
                if (a1 > a2 * 3 && other.interactive) return false;
            }
        }
        return true;
    });

    filtered.sort((a, b) => {
        // 优先级 1: 视口内元素优先
        const aInVP = isInViewport(a.bbox);
        const bInVP = isInViewport(b.bbox);
        if (aInVP !== bInVP) return aInVP ? -1 : 1;
        // 优先级 2: 按 Y 位置排序（从上到下）
        if (Math.abs(a.bbox.y - b.bbox.y) >= 10) return a.bbox.y - b.bbox.y;
        // 优先级 3: 同一行按 X 位置（从左到右）
        return a.bbox.x - b.bbox.x;
    });

    const out = filtered.slice(0, maxCount);
    out.forEach((r, i) => { r.index = i; });
    return out;
}
