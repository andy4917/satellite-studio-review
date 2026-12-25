/** 지도의 WebGL 화면은 내보낸 다음 비워진다. 그린 그림을 그 자리에서 옮겨 두어, 검사가 사람이 본 그대로를 나중에 읽는다. */
export const keepFrames = () => {
  if (window.__layers) return
  const kind = WebGL2RenderingContext.prototype, { clear, drawArrays, drawElements } = kind, copy = document.createElement('canvas'), g = copy.getContext('2d')
  const shown = (gl) => !gl.getParameter(gl.FRAMEBUFFER_BINDING), after = (gl) => {
    if (!shown(gl)) return
    if (copy.width !== gl.canvas.width || copy.height !== gl.canvas.height) Object.assign(copy, { width: gl.canvas.width, height: gl.canvas.height }); else g.clearRect(0, 0, copy.width, copy.height)
    g.drawImage(gl.canvas, 0, 0)
    window.__painted?.(copy)
  }
  kind.clear = function (...bits) { clear.apply(this, bits); if (shown(this)) g.clearRect(0, 0, copy.width, copy.height) }
  kind.drawArrays = function (...what) { drawArrays.apply(this, what); after(this) }
  kind.drawElements = function (...what) { drawElements.apply(this, what); after(this) }
  /** 아래부터 칸의 그림, 숫자와 표식. */
  window.__layers = () => [copy, document.querySelector('.map-canvas canvas:last-of-type')]
}
