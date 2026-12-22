/**
 * 确认框的两颗按钮：**写动作，不写「确定」** —— 扫一眼按钮就知道点下去会怎样。
 * 取消那颗的字跟着 Quasar 的语言包走
 */
export const askTo = (label: string) => ({
  ok: { label, flat: true, noCaps: true },
  cancel: { flat: true, noCaps: true },
})

/** 会丢东西的：红字，焦点停在「取消」上 —— 桌面上顺手一个回车不该把账删掉 */
export const askToLose = (label: string) => ({
  ok: { label, flat: true, noCaps: true, color: 'negative' },
  cancel: { flat: true, noCaps: true },
  focus: 'cancel' as const,
})
