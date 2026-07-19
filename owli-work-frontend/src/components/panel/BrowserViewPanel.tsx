/**
 * 浏览器自动化视图面板
 */
import { useState, useEffect } from 'react'
import { useBrowserStore, getBrowserFrame, connectBrowser } from '@/stores/browserStore'
import { BrowserView } from '../browser/BrowserView'
import { BrowserToolbar } from '../browser/BrowserToolbar'
import { OperationLog } from '../browser/OperationLog'
import { ReplayControls } from '../browser/ReplayControls'

export function BrowserViewPanel() {
  const currentUrl = useBrowserStore((s) => s.currentUrl)
  const currentTitle = useBrowserStore((s) => s.currentTitle)
  const sessionActive = useBrowserStore((s) => s.sessionActive)
  const connected = useBrowserStore((s) => s.connected)
  const frameTick = useBrowserStore((s) => s.frameTick)
  const hasFrame = useBrowserStore((s) => s.hasFrame)
  const frameSize = useBrowserStore((s) => s.frameSize)
  const operations = useBrowserStore((s) => s.operations)
  const recordings = useBrowserStore((s) => s.recordings)
  const replaying = useBrowserStore((s) => s.replaying)
  const replayProgress = useBrowserStore((s) => s.replayProgress)
  const error = useBrowserStore((s) => s.error)
  const marks = useBrowserStore((s) => s.marks)
  const showMarks = useBrowserStore((s) => s.showMarks)
  const [drawerTab, setDrawerTab] = useState<'log' | 'replay'>('log')

  // 首次挂载时建立 /ws/browser 连接，订阅事件总线以接收 LLM 驱动的浏览器事件
  useEffect(() => {
    connectBrowser()
  }, [])

  return (
    <div className="browser-view-panel">
      <BrowserToolbar
        url={currentUrl}
        title={currentTitle}
        sessionActive={sessionActive}
        connected={connected}
        onNavigate={(url) => useBrowserStore.getState().open(url)}
        onClose={() => useBrowserStore.getState().close()}
      />
      <div className="browser-panel-view">
        {marks.length > 0 && (
          <button
            className="browser-view-toggle browser-marks-toggle"
            onClick={() => useBrowserStore.getState().toggleMarks()}
            title={showMarks ? '隐藏编号标注' : '显示编号标注'}
          >
            <span>{showMarks ? '隐藏编号' : `显示编号 (${marks.length})`}</span>
          </button>
        )}
        <BrowserView
          getFrame={getBrowserFrame}
          frameTick={frameTick}
          hasFrame={hasFrame}
          frameSize={frameSize}
          sessionActive={sessionActive}
          onAction={useBrowserStore.getState().action}
          marks={marks}
          showMarks={showMarks}
        />
      </div>
      <div className="browser-drawer">
        <div className="browser-drawer-tabs">
          <button className={`browser-drawer-tab ${drawerTab === 'log' ? 'active' : ''}`} onClick={() => setDrawerTab('log')}>
            操作日志{operations.length > 0 && <span className="browser-badge">{operations.length}</span>}
          </button>
          <button className={`browser-drawer-tab ${drawerTab === 'replay' ? 'active' : ''}`} onClick={() => setDrawerTab('replay')}>
            回放{replaying && <span className="browser-badge browser-badge-active">●</span>}
          </button>
        </div>
        <div className="browser-drawer-content">
          {drawerTab === 'log' && <OperationLog operations={operations} />}
          {drawerTab === 'replay' && (
            <ReplayControls
              recordings={recordings} replaying={replaying} progress={replayProgress}
              onStartReplay={useBrowserStore.getState().startReplay}
              onPauseReplay={useBrowserStore.getState().pauseReplay}
              onResumeReplay={useBrowserStore.getState().resumeReplay}
              onStopReplay={useBrowserStore.getState().stopReplay}
              onSetSpeed={useBrowserStore.getState().setReplaySpeed}
              onListRecordings={useBrowserStore.getState().listRecordings}
              onDeleteRecording={useBrowserStore.getState().deleteRecording}
            />
          )}
        </div>
      </div>
      {error && <div className="browser-panel-error">{error}</div>}
    </div>
  )
}
