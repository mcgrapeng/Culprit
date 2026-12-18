/**
 * 把一个文本文件交给浏览器下载。
 *
 * 为什么不用 `<a href="/api/.../evidence">` 直接链：那条路要服务端自己
 * 带 `Content-Disposition`，而 **XHR/fetch 拿不到那个响应头**（浏览器
 * 不暴露跨源/同源都一样）。文件名只能在这边拼 —— 所以文件名规则与
 * 服务端 `_filename` 保持一致。
 *
 * 用 Blob URL 而不是 `data:` URL：一份 50KB 以上的报告在 `data:` 里会
 * 撞到某些浏览器的 URL 长度上限，而 Blob URL 没这个限制。
 */
export function downloadTextFile(
  filename: string,
  text: string,
  mime = 'text/html;charset=utf-8',
): void {
  const blob = new Blob([text], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  // 立刻 revoke 会让某些浏览器的下载取消（它还没开始读那个 URL）。
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

/**
 * 导出的文件名 —— 与服务端 `routes/evidence.py::_filename` 同一规则。
 *
 * 对象名只留安全字符：一个带 `/` 的名字会让下载落到别的目录去。
 */
export function evidenceFilename(namespace: string, name: string): string {
  const safe = `${namespace}-${name}`.replace(/[^A-Za-z0-9._-]+/g, '_').slice(0, 120)
  // 只剩一串连字符时也要有个名字 —— 文件名不该是 `culprit-evidence--.html`。
  const stem = safe.replace(/^-+|-+$/g, '')
  return `culprit-evidence-${stem || 'pod'}.html`
}
