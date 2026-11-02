(() => {
  const toolbar = document.querySelector('.snapshot-toolbar');
  const history = toolbar?.querySelector(':scope > button');
  const help = toolbar?.querySelector(':scope > .help-trigger');
  const selector = [...(toolbar?.querySelectorAll('.select-custom > button, .select-native') || [])]
    .find((element) => element.getClientRects().length && getComputedStyle(element).display !== 'none');
  if (!toolbar || !history || !selector) return { ok: false, reason: 'Snapshot controls are missing.' };

  const bounds = (element) => {
    const rect = element.getBoundingClientRect();
    return { top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right };
  };
  const selectBounds = bounds(selector);
  const historyBounds = bounds(history);
  const sameRow = Math.abs(selectBounds.top - historyBounds.top) < Math.max(selector.offsetHeight, history.offsetHeight);
  const aligned = !sameRow || Math.abs(selectBounds.bottom - historyBounds.bottom) <= 1;
  const helpBounds = help ? bounds(help) : null;
  const helpAligned = !helpBounds || Math.abs((helpBounds.top + helpBounds.bottom) / 2 - (selectBounds.top + selectBounds.bottom) / 2) <= 1;
  const inViewport = [selectBounds, historyBounds].every((rect) => rect.left >= -1 && rect.right <= innerWidth + 1);
  const noPageOverflow = document.documentElement.scrollWidth <= innerWidth + 1;
  return { ok: aligned && helpAligned && inViewport && noPageOverflow, sameRow, bottomDifference: historyBounds.bottom - selectBounds.bottom, helpAligned, inViewport, noPageOverflow };
})()
