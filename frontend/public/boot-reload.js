/**
 * 启动降级界面的「重新载入」按钮。
 *
 * **为什么它是一个文件而不是一个内联属性。** CSP 的 `script-src 'self'`
 * 不给 `'unsafe-inline'` —— 页面里不许有内联脚本。这个按钮原来写的是
 * `onclick="window.location.reload()"`，那正是一条内联脚本：策略一上，
 * 按钮就点了没反应（而它恰恰是「界面没加载起来」时读者唯一能按的按钮）。
 *
 * `public/` 下的文件由 vite 原样拷到 dist 根目录，所以它是同源脚本 ——
 * `'self'` 放行。
 */
document.addEventListener('click', function (event) {
  var target = event.target
  if (!(target instanceof Element)) return
  if (target.getAttribute('data-reload') === null) return
  window.location.reload()
})
