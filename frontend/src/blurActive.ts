/**
 * 让正在打字的那个框先失焦。
 *
 * 设置、备忘里的框都是**失焦即存**，而 iOS 上点按钮、点开关不会让输入框失焦：框跟着折叠收掉了、
 * 或者别处一存成功整屏重画，刚打的字就没了，也没有任何提示。凡是会让框消失或重画的动作，先调它
 */
export function blurActive(): void {
  if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
}
