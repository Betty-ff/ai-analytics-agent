"""
共享线性图标库（内联 SVG）
供前端 HTML 与后端生成的图表/指标卡复用，保证全站图标风格一致。
用法：
    from ui.ui_icons import icon_svg
    html = icon_svg("cart", color="#1e40af", size=14)
"""
import os

ICON_PATHS = {
    # 指标 / 业务
    "orders": '<path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><line x1="3" y1="6" x2="21" y2="6"/><path d="M16 10a4 4 0 0 1-8 0"/>',
    "revenue": '<line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
    "users": '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "tag": '<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><line x1="7" y1="7" x2="7.01" y2="7"/>',
    "returns": '<polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>',
    "profit": '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
    # 操作
    "refresh": '<path d="M20 11a8.1 8.1 0 0 0-14.5-4.9L3 9m0-5v5h5M4 13a8.1 8.1 0 0 0 14.5 4.9L21 15m0 5v-5h-5"/>',
    "play": '<polygon points="5 3 19 12 5 21 5 3"/>',
    "reset": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5"/>',
    "search": '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.7" y2="16.7"/>',
    "upload": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    # 物件
    "doc": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>',
    "eye": '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
    "chart": '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
    "box": '<path d="M21 16V8a2 2 0 0 0-1-1.7l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.7l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.3 7 12 12 20.7 7"/><line x1="12" y1="22" x2="12" y2="12"/>',
    "pie": '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/><path d="M22 12A10 10 0 0 0 12 2v10z"/>',
    "calendar": '<rect x="3" y="4" width="18" height="17" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
    "coin": '<circle cx="12" cy="12" r="9"/><path d="M14.5 9.5a3 3 0 0 0-5 2c0 2.5 5 1 5 3.5a3 3 0 0 1-5 2M12 7v10"/>',
    "map": '<polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"/><line x1="8" y1="2" x2="8" y2="18"/><line x1="16" y1="6" x2="16" y2="22"/>',
    "scatter": '<circle cx="7" cy="7" r="2.5"/><circle cx="17" cy="6" r="2"/><circle cx="11" cy="14" r="2.5"/><circle cx="19" cy="16" r="2"/><circle cx="6" cy="18" r="1.8"/>',
    "layers": '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
    "target": '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
    "chat": '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22z"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m4 18 5-5 4 4 3-3 4 4"/>',
    "mic": '<path d="M4 9v6"/><path d="M8 6v12"/><path d="M12 4v16"/><path d="M16 7v10"/><path d="M20 9v6"/>',
}

_SVG_HEAD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
             'stroke="black" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">')


def icon_svg(name, color="#1e40af", size=16, style=""):
    """返回内联 SVG 字符串（用于 HTML 片段）。"""
    body = ICON_PATHS.get(name, ICON_PATHS["doc"])
    style_attr = f' style="{style}"' if style else (
        ' style="vertical-align:middle;margin-right:6px;"')
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round"{style_attr}>{body}</svg>')


def data_uri(name):
    """返回 SVG 的 data URI（用于 CSS mask）。"""
    body = ICON_PATHS.get(name, ICON_PATHS["doc"])
    svg = (_SVG_HEAD + body + '</svg>').replace('"', "'").replace('<', '%3C').replace('>', '%3E')
    return f"data:image/svg+xml,{svg}"


def icon_vars(names=None):
    """生成 CSS 自定义属性块，供 :root 使用。"""
    keys = names or ICON_PATHS.keys()
    return "\n".join(f'    --ic-{k}: url("{data_uri(k)}");' for k in keys)
