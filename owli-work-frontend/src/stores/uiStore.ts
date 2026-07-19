/**
 * UI 状态 Store
 *
 * 管理侧边栏、设置面板、右侧面板的开关与视图切换。
 */
import { create } from 'zustand'

interface UIState {
  sidebarOpen: boolean
  settingsOpen: boolean
  rightPanelOpen: boolean
  rightPanelView: string
  chatAreaHidden: boolean
  /** 终端是否可见 */
  terminalVisible: boolean
  // actions
  toggleSidebar: () => void
  setSidebarOpen: (open: boolean) => void
  toggleSettings: () => void
  setSettingsOpen: (open: boolean) => void
  toggleRightPanel: () => void
  setRightPanel: (open: boolean, view?: string) => void
  openRightPanel: (view: string) => void
  toggleChatArea: () => void
  setChatAreaHidden: (hidden: boolean) => void
  toggleTerminal: () => void
}

export const useUIStore = create<UIState>((set, _get) => ({
  sidebarOpen: false,
  settingsOpen: false,
  rightPanelOpen: false,
  rightPanelView: 'browser',
  chatAreaHidden: false,
  terminalVisible: false,

  toggleSidebar: () => set((s) => ({ sidebarOpen: !s.sidebarOpen, rightPanelOpen: !s.sidebarOpen ? false : s.rightPanelOpen })),
  setSidebarOpen: (open) => set((s) => ({ sidebarOpen: open, rightPanelOpen: open ? false : s.rightPanelOpen })),
  toggleSettings: () => set((s) => ({ settingsOpen: !s.settingsOpen })),
  setSettingsOpen: (open) => set({ settingsOpen: open }),
  toggleRightPanel: () => set((s) => ({ rightPanelOpen: !s.rightPanelOpen, sidebarOpen: !s.rightPanelOpen ? false : s.sidebarOpen, chatAreaHidden: !s.rightPanelOpen ? s.chatAreaHidden : false })),
  setRightPanel: (open, view) =>
    set((s) => ({
      ...(view !== undefined ? { rightPanelOpen: open, rightPanelView: view } : { rightPanelOpen: open }),
      sidebarOpen: open ? false : s.sidebarOpen,
      chatAreaHidden: open ? s.chatAreaHidden : false,
    })),
  openRightPanel: (view) =>
    set({ rightPanelOpen: true, rightPanelView: view, sidebarOpen: false }),
  toggleChatArea: () => set((s) => ({ chatAreaHidden: !s.chatAreaHidden })),
  setChatAreaHidden: (hidden) => set({ chatAreaHidden: hidden }),
  toggleTerminal: () => set((s) => ({ terminalVisible: !s.terminalVisible })),
}))
