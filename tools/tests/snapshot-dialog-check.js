(() => {
  const row = document.querySelector('dialog[open] tbody tr');
  const summary = row?.querySelector('.snapshot-metadata > summary');
  if (!row || !summary) return { ok: false, reason: 'Snapshot history row is missing.' };
  const textBounds = (element) => {
    const range = document.createRange();
    range.selectNodeContents(element);
    return range.getBoundingClientRect();
  };
  const account = textBounds(row.cells[0]);
  const details = textBounds(summary);
  const difference = (details.top + details.bottom - account.top - account.bottom) / 2;
  return { ok: Math.abs(difference) <= 1 && summary.getBoundingClientRect().height >= 44, difference, targetHeight: summary.getBoundingClientRect().height };
})()
