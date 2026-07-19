/**
 * Monaco Editor 共享主题配置
 *
 * 统一代码编辑器、Markdown 编辑器、SQL 编辑器的主题定义，
 * 避免在多个组件中重复定义相同的颜色。
 */
import type { editor } from 'monaco-editor'

/** 通用编辑器背景色（深色） */
const BASE_COLORS: editor.IStandaloneThemeData['colors'] = {
  'editor.background': '#1e1e1e',
  'editor.foreground': '#d4d4d4',
  'editorLineNumber.foreground': '#858585',
  'editorLineNumber.activeForeground': '#c6c6c6',
  'editor.selectionBackground': '#264f78',
  'editor.lineHighlightBackground': '#2a2a2a',
  'editorCursor.foreground': '#aeafad',
}

/** 代码编辑器主题（完整版，含 indent guide、widget 等） */
export const CODE_THEME: editor.IStandaloneThemeData = {
  base: 'vs-dark',
  inherit: true,
  rules: [
    { token: 'comment', foreground: '6a9955', fontStyle: 'italic' },
    { token: 'keyword', foreground: '569cd6' },
    { token: 'string', foreground: 'ce9178' },
    { token: 'number', foreground: 'b5cea8' },
    { token: 'type', foreground: '4ec9b0' },
    { token: 'function', foreground: 'dcdcaa' },
    { token: 'variable', foreground: '9cdcfe' },
  ],
  colors: {
    ...BASE_COLORS,
    'editorIndentGuide.background': '#404040',
    'editorIndentGuide.activeBackground': '#707070',
    'editorGutter.background': '#1e1e1e',
    'editorWidget.background': '#252526',
    'editorWidget.border': '#454545',
    'editorSuggestWidget.background': '#252526',
    'editorSuggestWidget.border': '#454545',
    'editorSuggestWidget.selectedBackground': '#04395e',
    'scrollbarSlider.background': '#79797966',
    'scrollbarSlider.hoverBackground': '#646464b3',
    'scrollbarSlider.activeBackground': '#bfbfbf66',
    // Diff 编辑器专属配色
    'diffEditor.insertedTextBackground': '#23863640',
    'diffEditor.removedTextBackground': '#f8514933',
    'diffEditor.insertedLineBackground': '#23863626',
    'diffEditor.removedLineBackground': '#f851491a',
    'diffEditor.diagonalFill': '#454545',
    'diffEditorGutter.insertedLineBackground': '#23863633',
    'diffEditorGutter.removedLineBackground': '#f8514933',
    'diffEditorOverview.insertedForeground': '#23863699',
    'diffEditorOverview.removedForeground': '#f8514999',
  },
}

/** Markdown 编辑器主题（精简版） */
export const MD_THEME: editor.IStandaloneThemeData = {
  base: 'vs-dark',
  inherit: true,
  rules: [
    { token: 'comment', foreground: '6a9955' },
    { token: 'keyword', foreground: '569cd6' },
    { token: 'string', foreground: 'ce9178' },
    { token: 'number', foreground: 'b5cea8' },
  ],
  colors: { ...BASE_COLORS },
}

/** SQL 编辑器主题 */
export const SQL_THEME: editor.IStandaloneThemeData = {
  base: 'vs-dark',
  inherit: true,
  rules: [
    { token: 'keyword', foreground: '569cd6', fontStyle: 'bold' },
    { token: 'string', foreground: 'ce9178' },
    { token: 'number', foreground: 'b5cea8' },
    { token: 'comment', foreground: '6a9955', fontStyle: 'italic' },
    { token: 'operator', foreground: 'd4d4d4' },
    { token: 'type.identifier', foreground: '4ec9b0' },
  ],
  colors: { ...BASE_COLORS },
}

export const CODE_THEME_NAME = 'vs-dark-custom'
export const MD_THEME_NAME = 'md-dark'
export const SQL_THEME_NAME = 'sql-dark'

